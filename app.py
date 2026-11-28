import streamlit as st
import pandas as pd
import numpy as np
import os
import io
from datetime import datetime, timedelta
import dropbox
from dropbox.exceptions import ApiError, AuthError

# 1. Configuración de página y estilos personalizados (Modo Oscuro Puro)
st.set_page_config(page_title="Soccer Buddy LITE Pro", layout="wide", page_icon="⚽")

st.markdown("""
    <style>
        .stApp { background-color: #0d0d0d; }
        [data-testid="stSidebar"] { background-color: #031711; }
        h1, h2, h3, h4, p, span, label { color: #f5f2eb !important; }
        .stSlider, .stNumberInput, .stSelectbox, .stDateInput { color: #f5f2eb; }
        div[data-testid="stMetricBlock"] {
            background-color: #07261d;
            border: 1px solid #0d4234;
            border-radius: 8px;
            padding: 10px;
        }
    </style>
""", unsafe_allow_html=True)

# --- CONFIGURACIÓN GENERAL ---
DB_FILE = "historial_lite_analytics.xlsx"
DROPBOX_PATH = "/historial_lite_analytics.xlsx"
FC_MAX_HISTORICA = 195  # Ajusta según tu frecuencia cardíaca máxima real
FC_REPOSO = 58          # Frecuencia cardíaca en reposo estimada

COLUMNAS_BASE = [
    "Fecha", "Categoría", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Ritmo Medio (min/km)", "Velocidad Máx (km/h)", "Sprints",
    "FC Promedio (bpm)", "FC Máxima (bpm)", "Calorías Activas (kcal)",
    "Carga sRPE", "Carga TRIMP", "Carga Mecánica", "Eficiencia CV",
    "Densidad Sprints (sp/min)", "Distancia HSR Est (m)"
]

# --- FUNCIONES DE CONEXIÓN Y SINCRONIZACIÓN CON DROPBOX ---
def obtener_cliente_dropbox():
    """Inicializa el cliente de Dropbox usando st.secrets (soporta refresh_token o access_token)."""
    try:
        if "dropbox" in st.secrets:
            creds = st.secrets["dropbox"]
            if "refresh_token" in creds and "app_key" in creds and "app_secret" in creds:
                return dropbox.Dropbox(
                    app_key=creds["app_key"],
                    app_secret=creds["app_secret"],
                    oauth2_refresh_token=creds["refresh_token"]
                )
            elif "access_token" in creds:
                return dropbox.Dropbox(creds["access_token"])
    except Exception as e:
        st.sidebar.error(f"Error configurando secretos de Dropbox: {e}")
    return None

def cargar_datos():
    """Descarga el Excel desde Dropbox. Si no existe, usa respaldo local o crea uno nuevo."""
    dbx = obtener_cliente_dropbox()
    df = None
    origen = "Local"

    if dbx is not None:
        try:
            _, res = dbx.files_download(DROPBOX_PATH)
            df = pd.read_excel(io.BytesIO(res.content), engine="openpyxl")
            # Guardar copia espejo local
            df.to_excel(DB_FILE, index=False, engine="openpyxl")
            origen = "Dropbox Cloud ☁️"
        except ApiError as err:
            # Si el archivo aún no existe en Dropbox, intentamos cargar el local
            if os.path.exists(DB_FILE):
                df = pd.read_excel(DB_FILE, engine="openpyxl")
                origen = "Local (Pendiente subir a Dropbox)"
            else:
                df = pd.DataFrame(columns=COLUMNAS_BASE)
                origen = "Nueva Base de Datos"
        except AuthError:
            st.sidebar.error("❌ Token de Dropbox inválido o expirado.")
        except Exception as e:
            st.sidebar.warning(f"⚠️ No se pudo leer desde Dropbox: {e}")

    if df is None:
        if os.path.exists(DB_FILE):
            df = pd.read_excel(DB_FILE, engine="openpyxl")
            origen = "Local 💾"
        else:
            df = pd.DataFrame(columns=COLUMNAS_BASE)
            origen = "Nueva Base de Datos"

    # Asegurar compatibilidad de columnas (por si vienes de un Excel anterior)
    for col in COLUMNAS_BASE:
        if col not in df.columns:
            if col == "Categoría" and "Tipo Sesión" in df.columns:
                df["Categoría"] = df["Tipo Sesión"]
            else:
                df[col] = 0.0 if col not in ["Fecha", "Categoría"] else ""

    if not df.empty:
        df["Fecha"] = pd.to_datetime(df["Fecha"])

    return df[COLUMNAS_BASE], origen

def guardar_datos(df):
    """Guarda el DataFrame localmente y lo sube/sobrescribe en Dropbox."""
    df_guardar = df.copy()
    df_guardar.to_excel(DB_FILE, index=False, engine="openpyxl")

    dbx = obtener_cliente_dropbox()
    if dbx is not None:
        try:
            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
                df_guardar.to_excel(writer, index=False)
            buffer.seek(0)
            dbx.files_upload(
                buffer.read(),
                DROPBOX_PATH,
                mode=dropbox.files.WriteMode.overwrite
            )
            return True, "Sincronizado en Dropbox ☁️"
        except Exception as e:
            return False, f"Guardado local, pero falló Dropbox: {e}"
    return False, "Guardado solo localmente (Secrets de Dropbox no detectados)"

# --- MOTOR DE CÁLCULO UNIFICADO (ESTILO STATSPORTS) ---
def calcular_metricas_multideporte(categoria, duracion, esfuerzo, fc_prom, fc_max, calorias,
                                   distancia=0.0, vel_max=0.0, sprints=0, ritmo_medio=0.0):
    # 1. Carga Interna Subjetiva (sRPE) - Universal
    carga_srpe = round(duracion * esfuerzo, 1)

    # 2. Carga Interna Cardiovascular (TRIMP de Banister por Reserva Cardíaca) - Universal
    hrr = (fc_prom - FC_REPOSO) / (FC_MAX_HISTORICA - FC_REPOSO)
    hrr = max(0.05, min(hrr, 1.2))
    carga_trimp = round(duracion * hrr * (0.64 * np.exp(1.92 * hrr)), 1)

    # 3. Métricas Mecánicas / Externas según Categoría
    if categoria in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        # Fútbol 5 tiene mayor densidad de frenadas y giros por minuto
        factor_intensidad = 1.15 if categoria == "Partido futbol 5" else (1.05 if categoria == "Partido futbol 11" else 1.0)
        carga_mecanica = round(((distancia * 95) + (sprints * 14)) * factor_intensidad, 1)
        # Estimación de Distancia a Alta Intensidad (HSR > 19.8 km/h)
        distancia_hsr = round((distancia * 1000 * 0.08) + (sprints * 18), 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        ritmo_calc = round(duracion / distancia, 2) if distancia > 0 else 0.0

    elif categoria == "Salida a correr":
        sprints = 0
        densidad_sprints = 0.0
        ritmo_calc = ritmo_medio
        vel_max = round(60 / ritmo_medio, 1) if ritmo_medio > 0 else 0.0
        # Impacto mecánico continuo de carrera
        carga_mecanica = round(distancia * 110, 1)
        # Si el ritmo es rápido (< 4:30 min/km), suma metros de alta intensidad
        factor_hsr = 0.25 if (0 < ritmo_medio <= 4.5) else (0.10 if ritmo_medio <= 5.2 else 0.02)
        distancia_hsr = round(distancia * 1000 * factor_hsr, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

    else:  # Entrenamiento de fuerza
        distancia = 0.0
        vel_max = 0.0
        sprints = 0
        densidad_sprints = 0.0
        ritmo_calc = 0.0
        distancia_hsr = 0.0
        # Carga neuromuscular equivalente basada en sRPE e intensidad calórica
        densidad_cal = calorias / duracion if duracion > 0 else 5.0
        carga_mecanica = round((carga_srpe * 0.85) + (densidad_cal * 8), 1)
        eficiencia_cv = round(calorias / fc_prom, 2) if fc_prom > 0 else 0.0

    return {
        "Distancia (km)": round(distancia, 2),
        "Ritmo Medio (min/km)": round(ritmo_calc, 2),
        "Velocidad Máx (km/h)": round(vel_max, 1),
        "Sprints": int(sprints),
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr
    }

# --- CARGA INICIAL DE DATOS ---
df_historial, estado_sync = cargar_datos()

# --- BARRA LATERAL IZQUIERDA ---
with st.sidebar:
    logo_path = "logo_lite.png"
    if os.path.exists(logo_path):
        st.image(logo_path, use_container_width=True)
    else:
        st.markdown("## ⚽ Soccer Buddy LITE")

    st.caption(f"Estado DB: **{estado_sync}**")
    if st.button("🔄 Sincronizar desde Dropbox", use_container_width=True):
        st.rerun()

    st.divider()
    st.markdown("### 📝 Registrar Nueva Sesión")

    # Selector de categoría FUERA del form para que los campos cambien dinámicamente
    categoria = st.selectbox(
        "Categoría de Sesión",
        [
            "Entrenamiento de Futbol",
            "Partido futbol 11",
            "Partido futbol 5",
            "Salida a correr",
            "Entrenamiento de fuerza"
        ]
    )

    with st.form("form_registro", clear_on_submit=True):
        fecha = st.date_input("Fecha de la Sesión", datetime.today())
        duracion = st.number_input("Duración Total (min)", min_value=1, max_value=300, value=60)
        esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)

        # Inputs dinámicos según fuente (Pitch Pulse vs Apple Watch Entreno)
        distancia = 0.0
        vel_max = 0.0
        sprints = 0
        ritmo_medio = 0.0

        if categoria in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
            st.markdown("**Datos Pitch Pulse (Apple Watch):**")
            distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=25.0, value=6.0, step=0.1)
            vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=45.0, value=25.0, step=0.1)
            sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=14)

        elif categoria == "Salida a correr":
            st.markdown("**Datos App Entreno (Apple Watch):**")
            distancia = st.number_input("Distancia Recorrida (km)", min_value=0.1, max_value=50.0, value=5.0, step=0.1)
            ritmo_medio = st.number_input("Ritmo Medio (min/km, ej: 5.15)", min_value=2.0, max_value=15.0, value=5.10, step=0.05)

        else:
            st.info("💪 Modo Fuerza: Se calculará la carga interna y neuromuscular con tu FC, duración y RPE.")

        st.markdown("**Métricas Cardiovasculares (Apple Watch):**")
        fc_prom = st.number_input("FC Promedio (bpm)", min_value=40, max_value=220, value=148)
        fc_max = st.number_input("FC Máxima (bpm)", min_value=40, max_value=220, value=180)
        calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=3000, value=550)

        submit = st.form_submit_button("💾 Guardar y Subir a Dropbox", use_container_width=True)

        if submit:
            metricas = calcular_metricas_multideporte(
                categoria=categoria,
                duracion=duracion,
                esfuerzo=esfuerzo,
                fc_prom=fc_prom,
                fc_max=fc_max,
                calorias=calorias,
                distancia=distancia,
                vel_max=vel_max,
                sprints=sprints,
                ritmo_medio=ritmo_medio
            )

            nueva_fila = {
                "Fecha": pd.to_datetime(fecha),
                "Categoría": categoria,
                "Duración (min)": duracion,
                "Esfuerzo (1-10)": esfuerzo,
                "Distancia (km)": metricas["Distancia (km)"],
                "Ritmo Medio (min/km)": metricas["Ritmo Medio (min/km)"],
                "Velocidad Máx (km/h)": metricas["Velocidad Máx (km/h)"],
                "Sprints": metricas["Sprints"],
                "FC Promedio (bpm)": fc_prom,
                "FC Máxima (bpm)": fc_max,
                "Calorías Activas (kcal)": calorias,
                "Carga sRPE": metricas["Carga sRPE"],
                "Carga TRIMP": metricas["Carga TRIMP"],
                "Carga Mecánica": metricas["Carga Mecánica"],
                "Eficiencia CV": metricas["Eficiencia CV"],
                "Densidad Sprints (sp/min)": metricas["Densidad Sprints (sp/min)"],
                "Distancia HSR Est (m)": metricas["Distancia HSR Est (m)"]
            }

            df_historial = pd.concat([df_historial, pd.DataFrame([nueva_fila])], ignore_index=True)
            ok, msg = guardar_datos(df_historial)
            if ok:
                st.success(msg)
            else:
                st.warning(msg)
            st.rerun()

# --- CUERPO PRINCIPAL (DASHBOARD PRO) ---
st.title("⚽ Soccer Buddy - Versión LITE Pro")
st.subheader("Control Integral de Carga, Fatiga y Prevención de Lesiones (Multideporte)")

if not df_historial.empty:
    df_historial = df_historial.sort_values(by="Fecha").reset_index(drop=True)
    ultima_fecha = df_historial["Fecha"].max()

    # Agrupar por día calendario (fundamental si haces pesas en la mañana y fútbol en la noche)
    df_diario = df_historial.groupby(df_historial["Fecha"].dt.date).agg({
        "Carga TRIMP": "sum",
        "Carga sRPE": "sum",
        "Carga Mecánica": "sum",
        "Distancia (km)": "sum",
        "Distancia HSR Est (m)": "sum"
    }).reset_index()
    df_diario["Fecha"] = pd.to_datetime(df_diario["Fecha"])

    # --- 1. CÁLCULO DE ACWR (7:28 DÍAS) UNIFICADO ---
    carga_aguda = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=6))]["Carga TRIMP"].sum()
    carga_cronica_28 = df_diario[df_diario["Fecha"] >= (ultima_fecha - timedelta(days=27))]["Carga TRIMP"].sum()
    carga_cronica_sem = carga_cronica_28 / 4.0 if carga_cronica_28 > 0 else 1.0
    acwr = round(carga_aguda / carga_cronica_sem, 2)

    # --- 2. ÍNDICE DE MONOTONÍA Y TENSIÓN (FOSTER) ---
    rango_7d = pd.date_range(end=ultima_fecha.date(), periods=7)
    cargas_7d = []
    for d in rango_7d:
        val = df_diario[df_diario["Fecha"].dt.date == d.date()]["Carga sRPE"].sum()
        cargas_7d.append(val)
    media_7d = np.mean(cargas_7d)
    std_7d = np.std(cargas_7d)
    monotonia = round(media_7d / std_7d, 2) if std_7d > 0 else 0.0
    tension = round(sum(cargas_7d) * monotonia, 0)

    # Clasificación del Semáforo Científico
    if acwr < 0.8:
        estado_semaforo = "🟢 BAJO (Sub-entrenamiento / Descarga)"
        color_banner = "#1e8449"
        detalle_semaforo = "Carga aguda inferior a tu base crónica de 28 días. Buen estado de frescura, pero vigila no perder adaptación."
    elif 0.8 <= acwr <= 1.3:
        estado_semaforo = "🟢 ÓPTIMO (Sweet Spot - Riesgo Mínimo)"
        color_banner = "#27ae60"
        detalle_semaforo = "Equilibrio ideal entre fútbol, carrera y fuerza. Estás construyendo tolerancia sin disparar el riesgo de lesión."
    elif 1.3 < acwr <= 1.5:
        estado_semaforo = "🟡 PRECAUCIÓN (Acumulación de Fatiga)"
        color_banner = "#d4ac0d"
        detalle_semaforo = "Pico moderado de carga semanal. Modera el volumen de pesas o carrera antes de tu próximo partido."
    else:
        estado_semaforo = "🔴 PELIGRO (Sobrecarga / Alto Riesgo de Lesión)"
        color_banner = "#c0392b"
        detalle_semaforo = "Incremento brusco de carga (>1.5). Prioriza recuperación activa, sueño y descarga muscular."

    st.markdown(f"""
    <div style="background-color:{color_banner}; padding:18px; border-radius:10px; text-align:center; margin-bottom: 12px;">
        <h2 style="color:white !important; margin:0; font-weight: bold;">Ratio ACWR Global: {acwr}</h2>
        <h4 style="color:white !important; margin:5px 0 0 0;">{estado_semaforo}</h4>
    </div>
    """, unsafe_allow_html=True)
    st.caption(f"ℹ️ *{detalle_semaforo}*")

    # KPIs Globales de Fatiga y Carga Semanal
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Carga Aguda (7d TRIMP)", f"{round(carga_aguda, 1)}")
    k2.metric("Base Crónica (Prom. 28d)", f"{round(carga_cronica_sem, 1)}")
    k3.metric("Monotonía Semanal", f"{monotonia}", help="Ideal < 2.0. Valores altos indican falta de días de recuperación real.")
    k4.metric("Tensión (Strain)", f"{int(tension)}", help="Carga semanal x Monotonía. Mide el estrés global de la semana.")

    st.divider()

    # Métricas de la última sesión
    ultima_sesion = df_historial.iloc[-1]
    st.write(f"### 📊 Última Sesión Registrada: **{ultima_sesion['Categoría']}** ({ultima_sesion['Fecha'].strftime('%d/%m/%Y')})")

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Carga sRPE", f"{ultima_sesion['Carga sRPE']}")
    m2.metric("Carga TRIMP", f"{ultima_sesion['Carga TRIMP']}")
    m3.metric("Carga Mecánica", f"{ultima_sesion['Carga Mecánica']}")
    m4.metric("Eficiencia CV", f"{ultima_sesion['Eficiencia CV']}")
    m5.metric("Dist. HSR Est.", f"{int(ultima_sesion['Distancia HSR Est (m)'])} m")

    st.divider()

    # --- GRÁFICOS TIPO GPS PROFESIONAL ---
    col_g1, col_g2 = st.columns(2)

    with col_g1:
        st.write("### 📈 Evolución de Carga Interna vs. Mecánica")
        df_chart = df_diario.set_index("Fecha")[["Carga TRIMP", "Carga Mecánica"]]
        st.line_chart(df_chart)

    with col_g2:
        st.write("### 🧩 Distribución de Carga por Categoría")
        df_cat = df_historial.groupby("Categoría")["Carga TRIMP"].sum()
        st.bar_chart(df_cat)

    st.divider()

    # --- HISTORIAL Y GESTIÓN DE REGISTROS ---
    with st.expander("📋 Ver Historial Completo y Gestión de Registros", expanded=False):
        df_mostrar = df_historial.sort_values(by="Fecha", ascending=False).copy()
        df_mostrar["Fecha"] = df_mostrar["Fecha"].dt.strftime("%Y-%m-%d")
        st.dataframe(df_mostrar, use_container_width=True)

        if len(df_historial) > 0:
            st.markdown("#### 🗑️ Eliminar un registro")
            opciones_borrar = [
                f"{idx} | {row['Fecha'].strftime('%Y-%m-%d')} - {row['Categoría']} ({row['Duración (min)']} min)"
                for idx, row in df_historial.iterrows()
            ]
            seleccion = st.selectbox("Selecciona el registro a eliminar:", opciones_borrar)
            if st.button("Eliminar registro seleccionado"):
                idx_borrar = int(seleccion.split(" | ")[0])
                df_historial = df_historial.drop(index=idx_borrar).reset_index(drop=True)
                ok, msg = guardar_datos(df_historial)
                st.success(f"Registro eliminado. {msg}")
                st.rerun()

else:
    st.info("👋 ¡Bienvenido a Soccer Buddy LITE Pro! Registra tu primera sesión de Fútbol, Carrera o Fuerza en la barra lateral izquierda para comenzar a calcular tu ACWR y prevenir lesiones.")
