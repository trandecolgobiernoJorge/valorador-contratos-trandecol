"""Módulo independiente: no modifica perfiles ni fórmulas."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal, ROUND_HALF_UP
from copy import deepcopy
from io import BytesIO
import json
import hashlib
import uuid
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import pandas as pd
import streamlit as st
from docx import Document
from docx.text.paragraph import Paragraph

BASE = Path(__file__).resolve().parent
DEFAULTS = json.loads((BASE / "cotizacion_defaults.json").read_text(encoding="utf-8"))
TIPOS = ["Pickup doble cabina", "Camioneta SUV", "Automóvil", "Campero", "Van", "Microbús", "Buseta", "Bus", "Otro"]
MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()

COMBUSTIBLES = ["Diésel", "Gasolina", "Eléctrico"]
SUSTITUCION_DEFAULT = "Reemplazo inmediato del vehículo y/o conductor en caso de falla mecánica, siniestro, inmovilización o cualquier circunstancia que afecte el servicio, sin costo adicional para la entidad."

def texto_combustibles(seleccion):
    opciones = [v for v in COMBUSTIBLES if v in seleccion]
    if not opciones:
        return ""
    return (", ".join(opciones[:-1]) + " o " + opciones[-1] if len(opciones)>1 else opciones[0]) + "."

UNIDADES = {"Mensual": ("mensual", "mes"), "Día": ("diario", "día"), "Hora": ("por hora", "hora")}

def unidad(item):
    return UNIDADES[item.get("unidad", "Mensual")]

def cantidad_flota(items, modo="Mismos vehículos"):
    cantidades = [int(i["cantidad"]) for i in items]
    if not cantidades:
        return 0
    return sum(cantidades) if modo == "Vehículos diferentes" else max(cantidades)

def cantidad_texto(n):
    return f"{n} vehículo" if n == 1 else f"{n} vehículos"

def disponibilidad_prefijo(n):
    return f"Para el {cantidad_texto(n)}" if n == 1 else f"Para los {cantidad_texto(n)}"

def pesos(v):
    return int(Decimal(str(v)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def moneda(v):
    return "$" + f"{pesos(v):,}".replace(",", ".")

def agregar_valor_cotizacion(valor, perfil):
    if st.button("Agregar a cotización", key="cot_trasladar_normal"):
        if valor <= 0:
            st.warning("La tarifa debe ser positiva.")
            return
        st.session_state.setdefault("cot_items", []).append(
            {"id": str(uuid.uuid4()), "tipo": TIPOS[0], "cantidad": 1, "descripcion": "", "valor": pesos(valor), "unidad": "Mensual"})
        st.success(f"Valor unitario {moneda(valor)} agregado desde {perfil}. Abre Cotizaciones para completarlo.")

def _replace(p, key, value):
    marker = "{{" + key + "}}"
    if marker not in p.text:
        return False
    rs = [r for r in p.runs if r.text]
    full = "".join(r.text for r in rs)
    start = full.index(marker); end = start + len(marker)
    pos = 0
    for r in rs:
        old = r.text; nxt = pos + len(old)
        if pos < end and nxt > start:
            r.text = old[:max(0,start-pos)] + (str(value) if pos <= start < nxt else "") + old[max(0,end-pos):]
        pos = nxt
    return True

def _multiline(doc, key, text):
    marker = "{{" + key + "}}"
    p = next(p for p in doc.paragraphs if marker in p.text)
    lines = [x.strip().lstrip("• ").strip() for x in text.splitlines() if x.strip()]
    model = deepcopy(p._p)
    _replace(p, key, lines[0])
    last = p._p
    for line in lines[1:]:
        elem = deepcopy(model); last.addnext(elem)
        _replace(Paragraph(elem, p._parent), key, line); last = elem

def generar_documento(data, items):
    doc = Document(BASE / "plantilla_cotizacion.docx")
    fecha = data["fecha"]
    replacements = {"FECHA": f"{fecha.day:02d} de {MESES[fecha.month-1]} de {fecha.year}",
        "DESTINATARIO": data["cliente"], "VIGENCIA_CONTRATO": data["vigencia"],
        "DESCRIPCION_SERVICIO": data["servicio"], "VALIDEZ_DIAS": str(data["dias"])}
    for k,v in replacements.items():
        assert any(_replace(p,k,v) for p in doc.paragraphs), k
    _multiline(doc,"DESCRIPCION_VEHICULO",data["vehiculo"])
    _multiline(doc,"GARANTIAS",data["garantias"])
    table = doc.tables[1]
    unidades = {unidad(i)[0] for i in items}
    mixta = len(unidades) > 1
    etiqueta = next(iter(unidades)) if not mixta else ""
    for c, label in zip(table.rows[1].cells[3:], [
        ("Valor unitario por hora" if etiqueta == "por hora" else f"Valor {etiqueta} unitario") if etiqueta else "Valor unitario",
        ("Valor total por hora" if etiqueta == "por hora" else f"Valor {etiqueta} total") if etiqueta else "Valor total"]):
        runs = c.paragraphs[0].runs
        runs[0].text = label
        for r in runs[1:]:
            r.text = ""
    model = deepcopy(table.rows[2]._tr)
    table._tbl.remove(table.rows[2]._tr)
    for item in items:
        tr = deepcopy(model); table._tbl.append(tr)
        row = table.rows[-1]
        values = {"TIPO_VEHICULO": item["tipo"], "CANTIDAD": item["cantidad"],
            "DESCRIPCION_ITEM": item["descripcion"], "VALOR_UNITARIO": moneda(item["valor"]) + (f" / {unidad(item)[1]}" if mixta else ""),
            "VALOR_TOTAL": moneda(item["valor"] * item["cantidad"]) + (f" / {unidad(item)[1]}" if mixta else "")}
        for c,(k,v) in zip(row.cells,values.items()):
            assert _replace(c.paragraphs[0], k, v), k
    for row in doc.tables[2].rows:
        for k,v in {"TEC_TIPO": data["tipo_tec"],"TEC_CANTIDAD": data["cantidad_tec"],
                    "TEC_MODELO":data["modelo"],"TEC_DISPONIBILIDAD":data["disponibilidad"],
                    "TEC_COMBUSTIBLE":data["combustible"],"TEC_SUSTITUCION":data["sustitucion"]}.items():
            for p in row.cells[1].paragraphs:
                _replace(p,k,v)
    remaining = "".join(doc.element.body.xpath(".//w:t/text()"))
    if re.search(r"\{\{[A-Z_]+\}\}",remaining):
        raise ValueError("La plantilla contiene campos sin completar.")
    buf = BytesIO(); doc.save(buf); return buf.getvalue()

def convertir_a_pdf(documento_word):
    """Convierte el Word generado, sin alterar ni guardar datos en Supabase."""
    ejecutable = shutil.which("libreoffice") or shutil.which("soffice")
    if not ejecutable:
        raise RuntimeError("LibreOffice no está instalado.")
    with TemporaryDirectory(prefix="cot_pdf_") as carpeta:
        ruta = Path(carpeta)
        entrada = ruta / "cotizacion.docx"
        salida = ruta / "cotizacion.pdf"
        entrada.write_bytes(documento_word)
        proceso = subprocess.run(
            [ejecutable, "-env:UserInstallation=" + (ruta / "perfil").as_uri(),
             "--headless", "--convert-to", "pdf:writer_pdf_Export",
             "--outdir", str(ruta), str(entrada)],
            capture_output=True, timeout=90, check=False,
        )
        if proceso.returncode != 0 or not salida.is_file():
            raise RuntimeError("No se pudo convertir la cotización a PDF.")
        pdf = salida.read_bytes()
        if not pdf.startswith(b"%PDF-"):
            raise RuntimeError("La conversión no produjo un PDF válido.")
        return pdf


def registro(data,items,uid):
    # Mantener cada tarifa por separado: no sumar vigencias alternativas.
    requerimiento = " | ".join(f'{i["cantidad"]} × {i["tipo"]}: {i["descripcion"]}' for i in items)
    valor = " | ".join(f'{i["descripcion"]}: {moneda(i["valor"] * i["cantidad"])} / {unidad(i)[1]}' for i in items)
    return {"id":uid,"fecha":data["fecha"].isoformat(),"cliente":data["cliente"],
            "requerimiento":requerimiento,"valor":valor}

def guardar_registro(client, row):
    table = client.table("registro_cotizaciones")
    # Identificador estable por generación: un reintento no duplica una fila.
    try:
        table.insert(row).execute()
    except Exception:
        found = table.select("id").eq("id",row["id"]).execute()
        if not found.data:
            raise

def _historial(client):
    st.subheader("Registro de cotizaciones generadas")
    try:
        rows=[]; start=0
        while True:
            chunk=client.table("registro_cotizaciones").select("id,fecha,cliente,requerimiento,valor").order("fecha",desc=True).order("id").range(start,start+499).execute().data or []
            rows.extend(chunk)
            if len(chunk)<500: break
            start+=500
    except Exception:
        st.warning("No se pudo consultar el registro. Verifica que se ejecutó el SQL de instalación."); return
    if not rows:
        st.info("Aún no hay cotizaciones registradas."); return
    df=pd.DataFrame(rows)
    df["fecha"]=pd.to_datetime(df["fecha"]).dt.date
    filtro=st.text_input("Buscar cliente",key="cot_buscar")
    rango=st.date_input("Rango de fechas",(df.fecha.min(),df.fecha.max()),key="cot_rango")
    if filtro.strip(): df=df[df.cliente.str.contains(filtro.strip(),case=False,regex=False)]
    if isinstance(rango,(tuple,list)) and len(rango)==2: df=df[(df.fecha>=rango[0])&(df.fecha<=rango[1])]
    a,b=st.columns(2);a.metric("Cotizaciones generadas",len(df));b.metric("Clientes cotizados",df.cliente.nunique())
    df=df.rename(columns={"fecha":"Fecha","cliente":"Cliente","requerimiento":"Requerimiento","valor":"Valor ofertado"})[["Fecha","Cliente","Requerimiento","Valor ofertado"]]
    st.dataframe(df,hide_index=True,use_container_width=True)
    buf=BytesIO();export=df.copy()
    for col in ["Cliente","Requerimiento","Valor ofertado"]:
        export[col]=export[col].map(lambda x: "'"+x if isinstance(x,str) and x.lstrip().startswith(("=","+","-","@")) else x)
    export.to_excel(buf,index=False,engine="openpyxl")
    st.download_button("Descargar registro Excel",buf.getvalue(),"registro_cotizaciones.xlsx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",key="cot_excel")

def _reset_draft():
    for key in list(st.session_state):
        if key.startswith("cot_") and key not in {"cot_buscar", "cot_rango"}:
            del st.session_state[key]

def render_cotizaciones(client):
    st.subheader("Cotizaciones comerciales")
    crear,hist=st.tabs(["Nueva cotización","Registro"])
    with crear:
        st.button("Nueva cotización (limpiar formulario)", key="cot_reset", on_click=_reset_draft)
        st.caption("Selecciona la unidad de tarifa de cada ítem: mensual, día u hora. El valorador aporta el valor unitario por vehículo.")
        items=st.session_state.setdefault("cot_items",[])
        if st.button("Agregar ítem manual",key="cot_add"):
            items.append({"id":str(uuid.uuid4()),"tipo":TIPOS[0],"cantidad":1,"descripcion":"","valor":0,"unidad":"Mensual"})
        for item in list(items):
            uid=item["id"]
            with st.container(border=True):
                a,b=st.columns([3,1])
                item["tipo"]=a.selectbox("Tipo de vehículo",TIPOS,index=TIPOS.index(item["tipo"]) if item["tipo"] in TIPOS else 7,key=f"cot_tipo_{uid}")
                item["cantidad"]=b.number_input("Cantidad",min_value=1,value=int(item["cantidad"]),step=1,key=f"cot_cant_{uid}")
                if item["tipo"]=="Otro":
                    item["otro"]=st.text_input("Especificar tipo",key=f"cot_otro_{uid}")
                item["descripcion"]=st.text_input("Descripción del ítem / vigencia",value=item["descripcion"],key=f"cot_desc_{uid}")
                item["unidad"]=st.selectbox("Unidad de tarifa",list(UNIDADES),index=list(UNIDADES).index(item.get("unidad","Mensual")),key=f"cot_unidad_{uid}")
                item["valor"]=st.number_input(f"Valor unitario por {unidad(item)[1]} (COP)",min_value=0,value=int(item["valor"]),step=1000,key=f"cot_val_{uid}")
                st.write(f"**Valor total por {unidad(item)[1]}:** "+moneda(item["cantidad"]*item["valor"]))
                if st.button("Eliminar ítem",key=f"cot_del_{uid}"):
                    items.remove(item);st.rerun()
        modo = "Mismos vehículos"
        if len(items)>1:
            modo=st.radio("¿Los ítems corresponden a los mismos vehículos o a vehículos diferentes?",
                ["Mismos vehículos","Vehículos diferentes","Cantidad real diferente"],key="cot_modo_flota",
                help="Mismos vehículos: se toma la mayor cantidad de los ítems (por ejemplo, dos vigencias). Vehículos diferentes: se suman las cantidades.")
        n=cantidad_flota(items,modo)
        if modo=="Cantidad real diferente":
            n=st.number_input("Cantidad real de vehículos",min_value=1,value=max(1,n),step=1,key="cot_flota_manual")
        st.subheader("Información general")
        fecha=st.date_input("Fecha",datetime.now(ZoneInfo("America/Bogota")).date(),key="cot_fecha")
        cliente=st.text_input("Destinatario / cliente",key="cot_cliente")
        vigencia=st.text_area("Vigencia del contrato",DEFAULTS["vigencia"],key="cot_vig")
        dias=st.number_input("Validez de la oferta (días)",min_value=1,value=45,step=1,key="cot_dias")
        st.subheader("Condiciones particulares")
        servicio=st.text_area("Descripción del servicio",DEFAULTS["servicio"],height=120,key="cot_serv")
        vehiculo=st.text_area("Descripción del vehículo (una condición por línea)",DEFAULTS["vehiculo"],height=200,key="cot_veh")
        garantias=st.text_area("Se garantiza (una condición por línea)",DEFAULTS["garantias"],height=250,key="cot_gar")
        st.subheader("Especificaciones técnicas")
        st.caption("Cantidad sincronizada con la oferta económica. En varios ítems, se aplica la modalidad de flota indicada arriba.")
        tipo_tec=st.text_input("Tipo de vehículo",DEFAULTS["tipo_tec"],key="cot_tec_tipo")
        cantidad_tec=cantidad_texto(n) + "."
        st.write("**Cantidad de vehículos:** " + cantidad_tec)
        st.markdown("**Tipo de combustible**")
        seleccion = []
        for opcion, columna in zip(COMBUSTIBLES, st.columns(3)):
            if columna.checkbox(opcion, value=True, key=f"cot_comb_{opcion}"):
                seleccion.append(opcion)
        combustible=texto_combustibles(seleccion)
        modelo=st.text_input("Modelo",DEFAULTS["modelo"],key="cot_tec_model")
        sustitucion=st.text_area("Sustitución",SUSTITUCION_DEFAULT,height=120,key="cot_tec_sustitucion")
        resto_default="disponibilidad permanente, "+DEFAULTS["disponibilidad"].split(",",1)[1].strip()
        resto=st.text_area("Disponibilidad: horario, días y demás condiciones",resto_default,key="cot_tec_disp_cond")
        disponibilidad=disponibilidad_prefijo(n)+(": "+resto.strip() if resto.strip() else ".")
        st.caption("Así aparecerá en la matriz: "+disponibilidad)
        data=dict(fecha=fecha,cliente=cliente.strip(),vigencia=vigencia,dias=dias,servicio=servicio,vehiculo=vehiculo,garantias=garantias,tipo_tec=tipo_tec,cantidad_tec=cantidad_tec,modelo=modelo,disponibilidad=disponibilidad,combustible=combustible,sustitucion=sustitucion.strip())
        clean=[dict(i,tipo=i.get("otro","").strip() if i["tipo"]=="Otro" else i["tipo"]) for i in items]
        if clean:
            st.dataframe(pd.DataFrame([{"Tipo":i["tipo"],"Cantidad":i["cantidad"],"Descripción":i["descripcion"],"Unidad":unidad(i)[1],"Unitario":moneda(i["valor"]),"Total":moneda(i["valor"]*i["cantidad"])} for i in clean]),hide_index=True,use_container_width=True)
        fingerprint=hashlib.sha256(json.dumps([data,clean],default=str,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if st.button("Generar cotización",type="primary",key="cot_generar"):
            if not all(str(v).strip() for v in data.values()) or not resto.strip() or not clean or any(not i["tipo"] or not i["descripcion"].strip() or i["valor"]<=0 for i in clean):
                st.error("Completa todos los campos y agrega al menos un ítem con valor positivo.")
            else:
                try:
                    draft=st.session_state.get("cot_result",{})
                    uid=draft.get("uid") if draft.get("fingerprint")==fingerprint else str(uuid.uuid4())
                    payload=generar_documento(data,clean)
                    st.session_state["cot_result"]={"uid":uid,"fingerprint":fingerprint,"bytes":payload,"saved":False}
                    guardar_registro(client,registro(data,clean,uid))
                    st.session_state["cot_result"]["saved"]=True
                    st.success("Documento generado y registro guardado.")
                except Exception:
                    st.error("No fue posible completar la generación y el registro. Verifica la plantilla y la tabla SQL; puedes reintentar.")
        result=st.session_state.get("cot_result",{})
        if result.get("fingerprint")==fingerprint and result.get("saved"):
            nombre_cliente = re.sub(r"[^\w-]+", "_", cliente).strip("_")[:150] or "cliente"
            nombre_base = f"cotizacion_{fecha.isoformat()}_{nombre_cliente}"
            # Se convierte una sola vez por documento; las descargas no insertan registros.
            if "pdf" not in result and not result.get("pdf_error"):
                with st.spinner("Preparando PDF..."):
                    try:
                        result["pdf"] = convertir_a_pdf(result["bytes"])
                    except Exception:
                        result["pdf_error"] = True
            col_word, col_pdf = st.columns(2)
            col_word.download_button(
                "Descargar cotización Word", result["bytes"], nombre_base + ".docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                key="cot_descarga"
            )
            if "pdf" in result:
                col_pdf.download_button(
                    "Descargar cotización PDF", result["pdf"], nombre_base + ".pdf",
                    "application/pdf", key="cot_descarga_pdf"
                )
            else:
                col_pdf.warning("No fue posible preparar el PDF. El Word sigue disponible.")
                if col_pdf.button("Reintentar PDF", key="cot_pdf_reintentar"):
                    result.pop("pdf_error", None)
                    st.rerun()
        elif result and result.get("fingerprint")!=fingerprint:
            st.info("La información cambió. Genera nuevamente el documento.")
    with hist: _historial(client)
