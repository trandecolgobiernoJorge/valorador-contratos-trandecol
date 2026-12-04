# Valorador de contratos - despliegue en la nube

Esta versión conserva las pestañas, presentación, porcentajes predeterminados, fórmulas de valoración normal e inversa, exportación/importación JSON y gestión de contratos del notebook funcional. El único cambio funcional es el almacenamiento: los perfiles se leen y guardan en Supabase para que los usuarios compartan la misma información.

## Archivos
- `app.py`: aplicación Streamlit adaptada a Supabase.
- `requirements.txt`: dependencias.
- `supabase_schema.sql`: estructura de base de datos.
- `secrets_example.toml`: ejemplo de secretos; no subir secretos reales a GitHub.

## Requisitos previos
1. Repositorio privado de GitHub.
2. Proyecto Supabase.
3. Tabla `public.valorador_config` creada ejecutando `supabase_schema.sql` en SQL Editor.
4. En Supabase, Settings > API Keys, obtener Project URL y la clave `service_role`/Secret. Nunca usar la clave secreta en el navegador ni subirla a GitHub.

## Publicar en Streamlit Community Cloud
1. Sube `app.py` y `requirements.txt` a la raíz del repositorio privado.
2. En https://share.streamlit.io/ conecta GitHub y autoriza el repositorio privado.
3. Crea una app seleccionando el repositorio, rama principal y archivo `app.py`.
4. Antes de desplegar o desde App settings > Secrets, agrega los valores de `secrets_example.toml` con tus datos reales.
5. Guarda y espera el despliegue. Comparte la URL de la app y la contraseña `APP_PASSWORD` únicamente con los usuarios autorizados.

## Migrar perfiles que ya existen en el JSON
En la aplicación desplegada, entra a la pestaña **Contratos**, usa **Restaurar o incorporar contratos desde un archivo JSON**, selecciona el respaldo descargado de la versión anterior y pulsa **Importar contratos del archivo**. La importación combina los contratos; si un nombre ya existe, actualiza su configuración.

## Seguridad y operación
- No publiques `SUPABASE_SERVICE_ROLE_KEY`, contraseñas ni archivos `.env`.
- La clave service role permite acceso privilegiado y se usa solo desde el backend Streamlit.
- `APP_PASSWORD` es una contraseña compartida básica, no identifica individualmente a los usuarios. Para información contractual sensible, solicita aprobación de TI y considera autenticación individual y un plan con garantías de disponibilidad y copias de seguridad.
- La versión gratuita puede tener límites o pausas por inactividad. Exporta periódicamente el respaldo JSON.
