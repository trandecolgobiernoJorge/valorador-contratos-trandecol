import os
import math
import hmac
import hashlib
import time
import json
from pathlib import Path

import pandas as pd
import streamlit as st
from supabase import create_client
from cotizaciones import agregar_valor_cotizacion, render_cotizaciones

st.set_page_config(
    page_title="Valorador de contratos",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# La aplicación usa Supabase para que todos los usuarios compartan los mismos perfiles.
def get_secret(name, default=""):
    try:
        value = st.secrets.get(name, default)
    except Exception:
        value = default
    return os.getenv(name, value).strip() if isinstance(os.getenv(name, value), str) else value

SUPABASE_URL = get_secret("SUPABASE_URL")
SUPABASE_KEY = get_secret("SUPABASE_SERVICE_ROLE_KEY")
PERFILES_ACCESO = {
    "Líder de Gobierno": "APP_PASSWORD_LIDER",
    "Director de Gobierno": "APP_PASSWORD_DIRECTOR",
    "Comercial 1": "APP_PASSWORD_COMERCIAL_1",
    "Comercial 2": "APP_PASSWORD_COMERCIAL_2",
    "Comercial 3": "APP_PASSWORD_COMERCIAL_3",
    "Comercial 4": "APP_PASSWORD_COMERCIAL_4",
}
GOBIERNO = {"Líder de Gobierno", "Director de Gobierno"}


def accesos_validos():
    claves = {nombre: get_secret(secreto) for nombre, secreto in PERFILES_ACCESO.items()}
    if any(not isinstance(v, str) or len(v) < 12 or v.upper().startswith("REEMPLAZAR") for v in claves.values()):
        return {}
    if len(set(claves.values())) != len(claves):
        return {}
    return claves


def firma_sesion(perfil, clave):
    return hashlib.sha256((perfil + "\0" + clave).encode("utf-8")).hexdigest()


def perfil_autenticado(claves, sesion):
    perfil = sesion.get("acceso_perfil")
    firma = sesion.get("acceso_firma")
    if perfil not in claves or not isinstance(firma, str):
        return None
    return perfil if hmac.compare_digest(firma, firma_sesion(perfil, claves[perfil])) else None


def cerrar_sesion():
    # Impide que otro usuario herede cotizaciones, resultados o datos del formulario.
    st.session_state.clear()


def autenticar():
    claves = accesos_validos()
    if not claves:
        st.error("Configura seis contraseñas de acceso diferentes (mínimo 12 caracteres) en los Secrets de Streamlit.")
        st.stop()
    perfil = perfil_autenticado(claves, st.session_state)
    if perfil:
        return perfil
    st.session_state.pop("acceso_perfil", None)
    st.session_state.pop("acceso_firma", None)
    st.markdown('<div class="hero"><h1>Valorador de contratos</h1><p>Herramienta de valoración económica · Trandecol</p></div>', unsafe_allow_html=True)
    with st.form("form_acceso", clear_on_submit=True):
        seleccionado = st.selectbox("Perfil", list(PERFILES_ACCESO))
        entered = st.text_input("Contraseña de acceso", type="password")
        submit = st.form_submit_button("Ingresar", type="primary")
    if submit:
        if time.monotonic() < st.session_state.get("acceso_bloqueo", 0):
            st.warning("Espera unos segundos antes de volver a intentar.")
        elif hmac.compare_digest(entered.encode("utf-8"), claves[seleccionado].encode("utf-8")):
            cerrar_sesion()
            st.session_state["acceso_perfil"] = seleccionado
            st.session_state["acceso_firma"] = firma_sesion(seleccionado, claves[seleccionado])
            st.rerun()
        else:
            st.session_state["acceso_bloqueo"] = time.monotonic() + 3
            st.error("Perfil o contraseña incorrectos.")
    st.stop()


def exigir_gobierno():
    if perfil_activo not in GOBIERNO:
        st.error("No tienes permisos para acceder a esta función.")
        st.stop()

@st.cache_resource
def get_supabase_client(url, key):
    if not url or not key:
        return None
    return create_client(url, key)

st.markdown("""
<style>
    .stApp { background: #f5f7fb; }
    [data-testid="stHeader"] { background: rgba(255,255,255,0); }
    .block-container { padding-top: 1.6rem; padding-bottom: 2.5rem; max-width: 1450px; }
    .hero {
        padding: 1.35rem 1.6rem; border-radius: 18px;
        background: linear-gradient(115deg, #102a43 0%, #174c70 58%, #167d91 100%);
        color: white; margin-bottom: 1.2rem;
    }
    .hero h1 { color: white; margin: 0; font-size: 2rem; }
    .hero p { color: #d9edf5; margin: .35rem 0 0 0; font-size: 1rem; }
    .section-title { font-weight: 700; color: #16324f; font-size: 1.12rem; margin: .35rem 0 .7rem 0; }
    .small-note { color: #64748b; font-size: .84rem; }
    div[data-testid="stMetric"] {
        background: white; border: 1px solid #e6edf4; padding: 14px 16px;
        border-radius: 14px; box-shadow: 0 2px 8px rgba(15, 23, 42, .035);
    }
    div[data-testid="stTabs"] button { font-weight: 650; }
    .stButton button { border-radius: 10px; font-weight: 650; }
</style>
""", unsafe_allow_html=True)

NORMAL_DEFAULTS = {
    "Costo de Administración": 2.0,
    "Costo de Operación": 2.0,
    "Costo de Ventas": 2.0,
    "Imprevistos": 0.0,
    "Estampillas": 0.0,
    "Otros costos": 0.0,
    "Legalización": 0.0,
    "Incentivos": 3.0,
    "Pólizas": 0.0,
    "Costo Financiero": 0.5,
    "Industria y Comercio": 1.0,
    "Utilidad": 18.0,
    "IVA": 0.0,
}

INVERSE_DEFAULTS = {
    "Costo de Administración": 0.0,
    "Costo de Operación": 0.0,
    "Costo de Ventas": 0.0,
    "Imprevistos": 0.0,
    "Estampillas": 7.0,
    "Otros": 0.0,
    "Otros costos de ventas": 0.0,
    "Incentivos": 0.0,
    "Pólizas": 1.0,
    "Costo Financiero": 0.5,
    "Industria y Comercio": 1.0,
    "Utilidad": 10.0,
    "IVA": 0.0,
}

def default_profiles():
    return {
        "Configuración original Excel": {
            "normal": NORMAL_DEFAULTS.copy(),
            "inverso": INVERSE_DEFAULTS.copy(),
        }
    }

def load_profiles():
    if supabase is None:
        st.error("Falta configurar SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY en los secretos de Streamlit.")
        st.stop()
    try:
        result = supabase.table("valorador_config").select("profiles").eq("id", 1).execute()
        if result.data:
            data = result.data[0].get("profiles") or {}
            return data if isinstance(data, dict) and data else default_profiles()
        data = default_profiles()
        if perfil_activo in GOBIERNO:
            supabase.table("valorador_config").upsert({"id": 1, "profiles": data}).execute()
        return data
    except Exception as exc:
        st.error(f"No fue posible consultar Supabase: {exc}")
        st.info("Verifica que ejecutaste el SQL de creación de la tabla valorador_config y que los secretos estén correctos.")
        st.stop()

def save_profiles(data):
    exigir_gobierno()
    try:
        supabase.table("valorador_config").upsert({"id": 1, "profiles": data}).execute()
    except Exception as exc:
        st.error(f"No fue posible guardar los perfiles en Supabase: {exc}")
        st.stop()

def money(value):
    return "$ " + f"{value:,.0f}".replace(",", ".")

def percent(value):
    return f"{value:.2f}%".replace(".", ",")

def contract_selector(mode):
    names = list(profiles.keys())
    if not names:
        st.warning("Primero crea un contrato en la pestaña Contratos.")
        return None, None
    chosen = st.selectbox("Contrato", names, key=f"{mode}_contract_select")
    defaults = NORMAL_DEFAULTS if mode == "normal" else INVERSE_DEFAULTS
    stored = profiles.get(chosen, {}).get(mode, {})
    return chosen, {k: float(stored.get(k, v)) for k, v in defaults.items()}


def render_contracts():
    exigir_gobierno()
    st.markdown('<div class="section-title">Administración de contratos y porcentajes</div>', unsafe_allow_html=True)
    st.caption("Crea contratos y configura sus porcentajes para valoración normal e inversa. En las pestañas de valoración los porcentajes permanecerán ocultos.")

    st.markdown("**Respaldo de contratos**")
    backup_json = json.dumps(profiles, ensure_ascii=False, indent=2).encode("utf-8")
    st.download_button(
        "⬇ Descargar copia de seguridad (JSON)",
        data=backup_json,
        file_name="respaldo_contratos_valorador.json",
        mime="application/json",
        use_container_width=True,
    )
    uploaded_backup = st.file_uploader(
        "Restaurar o incorporar contratos desde un archivo JSON",
        type=["json"],
        key="contracts_backup_upload",
        help="Carga un respaldo anterior. Se incorporarán los contratos; si alguno tiene el mismo nombre, se actualizará su configuración.",
    )
    if uploaded_backup is not None:
        if st.button("Importar contratos del archivo", key="import_contracts_backup", use_container_width=True):
            try:
                imported = json.loads(uploaded_backup.getvalue().decode("utf-8"))
                if not isinstance(imported, dict) or not imported:
                    raise ValueError("El archivo no contiene contratos válidos.")
                normalized = {}
                for contract_name, config in imported.items():
                    if not isinstance(contract_name, str) or not contract_name.strip() or not isinstance(config, dict):
                        raise ValueError("El archivo contiene un contrato con estructura inválida.")
                    normal_cfg = config.get("normal", {})
                    inverse_cfg = config.get("inverso", {})
                    if not isinstance(normal_cfg, dict) or not isinstance(inverse_cfg, dict):
                        raise ValueError(f"La configuración del contrato '{contract_name}' no es válida.")
                    normalized[contract_name.strip()] = {
                        "normal": {k: float(normal_cfg.get(k, v)) for k, v in NORMAL_DEFAULTS.items()},
                        "inverso": {k: float(inverse_cfg.get(k, v)) for k, v in INVERSE_DEFAULTS.items()},
                    }
                profiles.update(normalized)
                save_profiles(profiles)
                st.success(f"Se importaron o actualizaron {len(normalized)} contrato(s).")
                st.rerun()
            except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
                st.error(f"No fue posible importar el archivo: {exc}")

    st.markdown("---")

    with st.form("create_contract_form", clear_on_submit=True):
        name_input = st.text_input("Nombre del contrato", placeholder="Ej. INVIMA - Transporte especial 2026")
        create = st.form_submit_button("Crear contrato", use_container_width=True)
    if create:
        name = name_input.strip()
        if not name:
            st.error("Escribe el nombre del contrato.")
        elif name in profiles:
            st.error("Ya existe un contrato con ese nombre.")
        else:
            profiles[name] = {"normal": NORMAL_DEFAULTS.copy(), "inverso": INVERSE_DEFAULTS.copy()}
            save_profiles(profiles)
            st.success(f"Contrato '{name}' creado.")
            st.rerun()

    if not profiles:
        st.info("Todavía no hay contratos creados.")
        return

    st.markdown("---")
    selected = st.selectbox("Selecciona el contrato que deseas configurar", list(profiles.keys()), key="manage_contract_select")
    current = profiles[selected]
    normal_values = {k: float(current.get("normal", {}).get(k, v)) for k, v in NORMAL_DEFAULTS.items()}
    inverse_values = {k: float(current.get("inverso", {}).get(k, v)) for k, v in INVERSE_DEFAULTS.items()}

    st.markdown(f"**Configuración del contrato: {selected}**")
    with st.form(f"edit_contract_form_{selected}"):
        tab_n, tab_i = st.tabs(["Porcentajes valoración normal", "Porcentajes valoración inversa"])
        edited_n, edited_i = {}, {}
        with tab_n:
            st.markdown("**Porcentajes aplicables a la valoración normal (%)**")
            cols = st.columns(3)
            for i, (label, value) in enumerate(normal_values.items()):
                with cols[i % 3]:
                    edited_n[label] = st.number_input(label, min_value=0.0, max_value=99.99, value=value, step=0.1, format="%.2f", key=f"contract_normal_{selected}_{label}")
        with tab_i:
            st.markdown("**Porcentajes aplicables a la valoración inversa (%)**")
            cols = st.columns(3)
            for i, (label, value) in enumerate(inverse_values.items()):
                with cols[i % 3]:
                    edited_i[label] = st.number_input(label, min_value=0.0, max_value=99.99, value=value, step=0.1, format="%.2f", key=f"contract_inverse_{selected}_{label}")
        save = st.form_submit_button("Guardar porcentajes del contrato", type="primary", use_container_width=True)

    if save:
        profiles[selected] = {"normal": {k: float(v) for k, v in edited_n.items()}, "inverso": {k: float(v) for k, v in edited_i.items()}}
        save_profiles(profiles)
        st.success(f"Porcentajes del contrato '{selected}' actualizados.")
        st.rerun()

    with st.expander("Eliminar contrato"):
        st.warning("Esta acción elimina el contrato y su configuración de porcentajes.")
        confirm = st.checkbox("Confirmo que deseo eliminar este contrato", key=f"confirm_delete_{selected}")
        if st.button("Eliminar contrato seleccionado", disabled=not confirm, key=f"delete_contract_{selected}"):
            profiles.pop(selected, None)
            save_profiles(profiles)
            st.rerun()


def make_table(rows):
    df = pd.DataFrame(rows, columns=["Concepto", "Base de cálculo", "Porcentaje", "Valor"])
    df = df[["Concepto", "Valor"]].copy()
    df["Valor"] = df["Valor"].map(money)
    return df

def calcular_precio_objetivo(subtotal, rates, base_total_keys, gran_total_objetivo):
    """Despeja la utilidad como porcentaje del total antes de IVA."""
    if gran_total_objetivo <= 0 or rates["IVA"] <= -100:
        raise ValueError("El gran total objetivo debe ser positivo y el IVA válido.")
    total = gran_total_objetivo / (1 + rates["IVA"] / 100)
    costos_fijos_total = sum(total * rates[k] / 100 for k in base_total_keys if k != "Utilidad")
    utilidad = total - subtotal - costos_fijos_total
    # Evita mostrar una pérdida ínfima causada únicamente por coma flotante.
    if math.isclose(utilidad, 0.0, abs_tol=1e-7):
        utilidad = 0.0
    porcentaje = utilidad / total * 100
    return total, utilidad, porcentaje


def render_normal():
    st.markdown('<div class="section-title">Valoración normal · De costo directo a gran total</div>', unsafe_allow_html=True)
    left, right = st.columns([0.9, 1.5], gap="large")
    with left:
        st.markdown("**1. Datos de entrada**")
        direct_cost = st.number_input(
            "Costo directo (C3)",
            min_value=0.0, value=350000.0, step=100000.0,
            format="%.0f", key="normal_direct_cost",
        )
        conductor = st.number_input(
            "Costo de conductor (valor fijo)",
            min_value=0.0, value=0.0, step=50000.0,
            format="%.0f", key="normal_conductor",
            help="En el Excel este valor se suma directamente al subtotal; no se calcula como porcentaje.",
        )
        profile, rates = contract_selector("normal")
        if rates is None:
            return
        usar_objetivo = st.checkbox(
            "Calcular utilidad con precio objetivo",
            key="normal_usar_objetivo",
            help="Mantiene todos los rubros del contrato excepto la utilidad, que se calcula para alcanzar el gran total indicado.",
        )
        objetivo = None
        if usar_objetivo:
            objetivo = st.number_input(
                "Gran total objetivo (incluido IVA)",
                min_value=1, value=10000000, step=1000,
                format="%d", key="normal_precio_objetivo",
                help="Precio máximo de oferta en pesos. En esta modalidad se respeta el valor exacto, sin redondearlo hacia arriba.",
            )

    # Replica de fórmulas de la hoja normal:
    # C5:C7 = porcentaje * C3; C8 = SUM(C3:C7)
    admin = direct_cost * rates["Costo de Administración"] / 100
    operation = direct_cost * rates["Costo de Operación"] / 100
    sales = direct_cost * rates["Costo de Ventas"] / 100
    subtotal = direct_cost + conductor + admin + operation + sales

    # C9:C17 = porcentaje * C18; C18 = C8 / (1 - suma porcentajes)
    base_total_keys = [
        "Imprevistos", "Estampillas", "Otros costos", "Legalización",
        "Incentivos", "Pólizas", "Costo Financiero", "Industria y Comercio", "Utilidad"
    ]
    # Copia local: la utilidad calculada no modifica el contrato guardado.
    rates = rates.copy()
    utilidad_contrato = rates["Utilidad"]
    utilidad_objetivo = None
    if usar_objetivo:
        try:
            total, utilidad_objetivo, rates["Utilidad"] = calcular_precio_objetivo(
                subtotal, rates, base_total_keys, objetivo
            )
        except ValueError as exc:
            st.error(str(exc))
            return
    else:
        total_rate = sum(rates[k] for k in base_total_keys) / 100
        if total_rate >= 1:
            st.error("La suma de los porcentajes calculados sobre el TOTAL debe ser inferior al 100%.")
            return
        total = subtotal / (1 - total_rate)
    base_rows = [
        ("Costo directo", "Entrada", None, direct_cost),
        ("Costo de conductor", "Valor fijo", None, conductor),
        ("Costo de Administración", "Costo directo", rates["Costo de Administración"], admin),
        ("Costo de Operación", "Costo directo", rates["Costo de Operación"], operation),
        ("Costo de Ventas", "Costo directo", rates["Costo de Ventas"], sales),
    ]
    rows = base_rows.copy()
    for key in base_total_keys:
        rows.append((key, "TOTAL (C18)", rates[key], total * rates[key] / 100))
    iva = total * rates["IVA"] / 100
    # En precio objetivo no se redondea hacia arriba: no debe superar el presupuesto.
    grand_total = objetivo if usar_objetivo else math.ceil((total + iva) / 1000) * 1000
    rows.extend([("TOTAL", "Subtotal / (1 - % sobre TOTAL)", None, total),
                 ("IVA", "TOTAL", rates["IVA"], iva),
                 ("GRAN TOTAL", "TOTAL + IVA", None, grand_total)])

    with right:
        st.markdown("**2. Resultado de la valoración**")
        m1, m2, m3 = st.columns(3)
        m1.metric("Costo directo", money(direct_cost))
        m2.metric("TOTAL antes de IVA", money(total))
        m3.metric("GRAN TOTAL", money(grand_total))
        if usar_objetivo:
            col_utilidad, col_porcentaje = st.columns(2)
            col_utilidad.metric("Utilidad calculada", money(utilidad_objetivo))
            col_porcentaje.metric(
                "Utilidad calculada (%)", percent(rates["Utilidad"]),
                delta=f"{rates['Utilidad'] - utilidad_contrato:+.2f} p.p.",
            )
            st.caption(f"Utilidad del contrato: {percent(utilidad_contrato)}. El ajuste es solo para esta valoración.")
            if utilidad_objetivo < 0:
                st.error("El precio objetivo no cubre todos los costos. La utilidad calculada es negativa (pérdida).")
            elif utilidad_objetivo == 0:
                st.warning("El precio objetivo cubre los costos, pero no genera utilidad.")
            else:
                st.success("Precio objetivo alcanzado conservando los demás porcentajes del contrato.")
        if perfil_activo in GOBIERNO:
            st.markdown("**Desglose de conceptos**")
            st.dataframe(make_table(rows), use_container_width=True, hide_index=True, height=520)
            csv = pd.DataFrame(rows, columns=["Concepto", "Base de cálculo", "Porcentaje", "Valor"])[["Concepto", "Valor"]].to_csv(index=False).encode("utf-8-sig")
            st.download_button("⬇ Descargar resultado en CSV", csv, "valoracion_normal.csv", "text/csv", use_container_width=True)
        agregar_valor_cotizacion(grand_total, profile)

def render_inverse():
    exigir_gobierno()
    st.markdown('<div class="section-title">Valoración inversa · De gran total a costo directo</div>', unsafe_allow_html=True)
    left, right = st.columns([0.9, 1.5], gap="large")
    with left:
        st.markdown("**1. Datos de entrada**")
        grand_total = st.number_input(
            "Gran total (C20)",
            min_value=0.0, value=40000000.0, step=1000000.0,
            format="%.0f", key="inverse_grand_total",
        )
        conductor = st.number_input(
            "Costo de conductor (valor fijo)",
            min_value=0.0, value=0.0, step=50000.0,
            format="%.0f", key="inverse_conductor",
            help="En la fórmula inversa se descuenta este valor fijo para despejar el costo directo.",
        )
        profile, rates = contract_selector("inverso")
        if rates is None:
            return

    # Replica de fórmulas de la hoja inverso:
    # C19 = C20 - (C20 / (1 + D19)); C18 = C20 - C19
    iva_rate = rates["IVA"] / 100
    if iva_rate <= -1:
        st.error("El porcentaje de IVA no es válido.")
        return
    iva = grand_total - (grand_total / (1 + iva_rate))
    total = grand_total - iva

    total_base_keys = [
        "Imprevistos", "Estampillas", "Otros", "Otros costos de ventas",
        "Incentivos", "Pólizas", "Costo Financiero", "Industria y Comercio", "Utilidad"
    ]
    total_costs = {k: total * rates[k] / 100 for k in total_base_keys}
    subtotal = total - sum(total_costs.values())

    direct_rates = (
        rates["Costo de Administración"] +
        rates["Costo de Operación"] +
        rates["Costo de Ventas"]
    ) / 100
    if direct_rates <= -1:
        st.error("Los porcentajes de administración, operación y ventas no permiten despejar el costo directo.")
        return
    direct_cost = subtotal / (1 + direct_rates) - conductor
    if direct_cost < 0:
        st.warning("Con estos porcentajes y el costo fijo del conductor, el costo directo calculado es negativo. Revisa los datos.")
    admin = direct_cost * rates["Costo de Administración"] / 100
    operation = direct_cost * rates["Costo de Operación"] / 100
    sales = direct_cost * rates["Costo de Ventas"] / 100

    rows = [
        ("COSTO DIRECTO", "Despeje desde subtotal", None, direct_cost),
        ("Costo de conductor", "Valor fijo", None, conductor),
        ("Costo de Administración", "Costo directo", rates["Costo de Administración"], admin),
        ("Costo de Operación", "Costo directo", rates["Costo de Operación"], operation),
        ("Costo de Ventas", "Costo directo", rates["Costo de Ventas"], sales),
        ("SubTotal", "Costo directo + conductor + costos 5 a 7", None, subtotal),
    ]
    for key in total_base_keys:
        rows.append((key, "TOTAL (C18)", rates[key], total_costs[key]))
    rows.extend([
        ("TOTAL", "Gran total - IVA", None, total),
        ("IVA", "Incluido en gran total", rates["IVA"], iva),
        ("GRAN TOTAL", "Dato de entrada (C20)", None, grand_total),
    ])

    with right:
        st.markdown("**2. Resultado de la valoración**")
        m1, m2, m3 = st.columns(3)
        m1.metric("GRAN TOTAL ingresado", money(grand_total))
        m2.metric("TOTAL antes de IVA", money(total))
        m3.metric("COSTO DIRECTO calculado", money(direct_cost))
        st.markdown("**Desglose de conceptos**")
        st.dataframe(make_table(rows), use_container_width=True, hide_index=True, height=520)
        csv = pd.DataFrame(rows, columns=["Concepto", "Base de cálculo", "Porcentaje", "Valor"])[["Concepto", "Valor"]].to_csv(index=False).encode("utf-8-sig")
        st.download_button("⬇ Descargar resultado en CSV", csv, "valoracion_inversa.csv", "text/csv", use_container_width=True)

# La autorización precede a cualquier acceso a la base de datos.
perfil_activo = autenticar()
supabase = get_supabase_client(SUPABASE_URL, SUPABASE_KEY)
profiles = load_profiles()

st.markdown("""
<div class="hero">
    <h1>Valorador de contratos</h1>
    <p>Calculadora financiera interactiva · Valoración normal e inversa</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown("## 📊 Panel de control")
    st.caption("Selecciona un contrato para aplicar automáticamente su configuración.")
    st.info("Los contratos y sus porcentajes se guardan automáticamente en la base de datos compartida.")
    st.markdown("---")
    st.markdown("**Nota de seguridad**")
    st.write(f"**Perfil activo:** {perfil_activo}")
    st.caption("Acceso individual. Usa únicamente información autorizada por la empresa.")
    st.button("Cerrar sesión", key="cerrar_sesion", on_click=cerrar_sesion)

def render_guide():
    exigir_gobierno()
    st.subheader("Cómo utilizar el aplicativo")
    st.markdown("""
    1. Ingresa a **Contratos** y crea un contrato con un nombre identificable.
    2. Selecciona el contrato y configura sus porcentajes para valoración normal e inversa.
    3. Guarda la configuración.
    4. En **Valoración normal** o **Valoración inversa**, selecciona el contrato en la lista desplegable.
    5. Ingresa el valor correspondiente y revisa el resultado. Los porcentajes se aplicarán automáticamente y no se mostrarán en estas pestañas.
    6. El desglose y el archivo CSV mostrarán únicamente **Concepto** y **Valor**.

    **Importante sobre la lógica del Excel:** el costo de conductor se trata como un valor fijo, no como porcentaje. En la hoja normal, administración, operación y ventas se calculan sobre el costo directo; los conceptos desde imprevistos hasta utilidad se calculan sobre el TOTAL. En la hoja inversa se mantiene el despeje indicado por las fórmulas originales.
    """)
    st.warning("La aplicación replica las fórmulas identificadas en el archivo entregado. Antes de usar resultados para presentar ofertas o comprometer valores contractuales, valida los porcentajes y el tratamiento tributario aplicable.")

# Únicamente se ejecutan los módulos autorizados para el perfil autenticado.
if perfil_activo in GOBIERNO:
    contracts_tab, normal_tab, inverse_tab, guide_tab, cotizaciones_tab = st.tabs(
        ["📁 Contratos", "🧮 Valoración normal", "↩️ Valoración inversa", "ℹ️ Guía de uso", "📄 Cotizaciones"])
    with contracts_tab:
        render_contracts()
    with normal_tab:
        render_normal()
    with inverse_tab:
        render_inverse()
    with guide_tab:
        render_guide()
    with cotizaciones_tab:
        render_cotizaciones(supabase)
else:
    normal_tab, cotizaciones_tab = st.tabs(["🧮 Valoración normal", "📄 Cotizaciones"])
    with normal_tab:
        render_normal()
    with cotizaciones_tab:
        render_cotizaciones(supabase)
