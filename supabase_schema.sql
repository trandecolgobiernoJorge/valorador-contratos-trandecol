-- Tabla utilizada por app.py para almacenar los perfiles compartidos.
CREATE TABLE IF NOT EXISTS public.valorador_config (
    id SMALLINT PRIMARY KEY CHECK (id = 1),
    profiles JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.valorador_config (id, profiles)
VALUES (1, '{}'::jsonb)
ON CONFLICT (id) DO NOTHING;

ALTER TABLE public.valorador_config ENABLE ROW LEVEL SECURITY;
-- La app usa la clave service_role exclusivamente en el servidor Streamlit.
-- No se debe crear una policy pública ni exponer esta clave en el navegador.
