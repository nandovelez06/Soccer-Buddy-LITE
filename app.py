import streamlit as st
import pandas as pd
import numpy as np
import os
import io
import base64
import requests
import unicodedata
import matplotlib.pyplot as plt
from datetime import datetime, timedelta, timezone
from fpdf import FPDF

# -------------------------------------------------------------------------
# 1. CONFIGURACIÓN DE PÁGINA Y ESTILOS (MODO OSCURO INSTITUCIONAL)
# -------------------------------------------------------------------------
st.set_page_config(page_title="Soccer Buddy LITE Pro", layout="wide", page_icon="⚽")

st.markdown("""
    <style>
        .stApp { background-color: #0d0d0d; }
        [data-testid="stSidebar"] { background-color: #031711; }
        h1, h2, h3, h4, p, span, label, div { color: #f5f2eb; }
        div[data-testid="stMetric"] {
            background-color: #07261d;
            border: 1px solid #0d4234;
            border-radius: 10px;
            padding: 12px 15px;
        }
        div[data-testid="stMetricValue"] {
            color: #2ecc71 !important;
            font-weight: 700;
        }
        .stButton > button, .stDownloadButton > button {
            background-color: #0d4234 !important;
            color: #f5f2eb !important;
            border: 1px solid #1e7e62 !important;
            border-radius: 8px !important;
            font-weight: 600 !important;
            width: 100%;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            background-color: #166650 !important;
            border-color: #2ecc71 !important;
        }
    </style>
""", unsafe_allow_html=True)

# -------------------------------------------------------------------------
# 2. CONSTANTES, ZONA HORARIA (COSTA RICA UTC-6) Y COLUMNAS
# -------------------------------------------------------------------------
TZ_CR = timezone(timedelta(hours=-6))
DB_FILE = "historial_lite_analytics.xlsx"
JUGADORES_INICIALES = ["Nando", "Douglas"]
FC_MAX_DEFAULT = 195
FC_REPOSO_DEFAULT = 58

CATEGORIAS = [
    "⚽ Entrenamiento de Futbol",
    "🏟️ Partido futbol 11",
    "👟 Partido futbol 5",
    "🏃 Salida a correr",
    "🏋️ Entrenamiento de fuerza",
    "⚡ Entrenamiento extra",
    "🧘 Descanso / Movilidad (Carga 0)"
]

MAPA_CATEGORIAS_LIMPIAS = {
    "⚽ Entrenamiento de Futbol": "Entrenamiento de Futbol",
    "🏟️ Partido futbol 11": "Partido futbol 11",
    "👟 Partido futbol 5": "Partido futbol 5",
    "🏃 Salida a correr": "Salida a correr",
    "🏋️ Entrenamiento de fuerza": "Entrenamiento de fuerza",
    "⚡ Entrenamiento extra": "Entrenamiento extra",
    "🧘 Descanso / Movilidad (Carga 0)": "Descanso / Movilidad",
    "Entrenamiento de Futbol": "Entrenamiento de Futbol",
    "Partido futbol 11": "Partido futbol 11",
    "Partido futbol 5": "Partido futbol 5",
    "Salida a correr": "Salida a correr",
    "Entrenamiento de fuerza": "Entrenamiento de fuerza",
    "Entrenamiento extra": "Entrenamiento extra",
    "Descanso / Movilidad": "Descanso / Movilidad",
    "Descanso / Movilidad (Carga 0)": "Descanso / Movilidad"
}

COLUMNAS_DB = [
    "Jugador", "FC Máx Perfil", "FC Reposo Perfil",
    "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
    "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)",
    "Sprints", "Cadencia (spm)", "FC Promedio (bpm)", "FC Máxima (bpm)",
    "Calorías Activas (kcal)", "Carga sRPE", "Carga TRIMP",
    "Carga Mecánica", "Eficiencia CV", "Densidad Sprints (sp/min)",
    "Distancia HSR Est (m)"
]

def ahora_cr():
    return datetime.now(TZ_CR).replace(tzinfo=None)

def limpiar_texto_pdf(texto):
    if pd.isna(texto) or texto is None:
        return ""
    s = str(texto).strip()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return s.strip()

def rescatar_categoria_fila(row):
    val = str(row.get("Tipo Sesión", "")).strip()
    if val in MAPA_CATEGORIAS_LIMPIAS:
        return MAPA_CATEGORIAS_LIMPIAS[val]
    val_sin_emoji = limpiar_texto_pdf(val)
    for k, v in MAPA_CATEGORIAS_LIMPIAS.items():
        if limpiar_texto_pdf(k).lower() == val_sin_emoji.lower() and val_sin_emoji != "":
            return v
    if val and val.lower() not in ["nan", "none", ""]:
        return val
    dist = float(row.get("Distancia (km)", 0) or 0)
    sprints = int(row.get("Sprints", 0) or 0)
    esf = float(row.get("Esfuerzo (1-10)", 0) or 0)
    if esf == 0 and dist == 0 and sprints == 0:
        return "Descanso / Movilidad"
    elif dist == 0 and sprints == 0:
        return "Entrenamiento de fuerza"
    elif dist > 0 and sprints == 0:
        return "Salida a correr"
    else:
        return "Entrenamiento de Futbol"

# -------------------------------------------------------------------------
# 3. MOTOR DE CÁLCULO UNIFICADO (ESTILO GPS STATSPORTS)
# -------------------------------------------------------------------------
def calcular_metricas_sesion(cat_limpia, duracion, esfuerzo, distancia, vel_max, ritmo, sprints, cadencia, fc_prom, fc_max_p, fc_rep_p):
    # Día de descanso completo con estiramiento y movilidad: carga estrictamente 0
    if cat_limpia == "Descanso / Movilidad":
        return {
            "Carga sRPE": 0.0,
            "Carga TRIMP": 0.0,
            "Carga Mecánica": 0.0,
            "Eficiencia CV": 0.0,
            "Densidad Sprints (sp/min)": 0.0,
            "Distancia HSR Est (m)": 0.0
        }

    carga_srpe = round(float(duracion) * float(esfuerzo), 1)
    rango_fc = max(float(fc_max_p) - float(fc_rep_p), 40.0)
    hrr = np.clip((float(fc_prom) - float(fc_rep_p)) / rango_fc, 0.0, 1.2)
    carga_trimp = round(float(duracion) * hrr * (0.64 * np.exp(1.92 * hrr)), 1)

    if cat_limpia in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
        densidad_sprints = round(sprints / duracion, 2) if duracion > 0 else 0.0
        factor_cat = 1.20 if cat_limpia == "Partido futbol 11" else (1.15 if cat_limpia == "Partido futbol 5" else 1.0)
        factor_vel = max(vel_max / 22.0, 0.8) if vel_max > 0 else 1.0
        carga_mecanica = round(((distancia * 42.0) + (sprints * 14.0 * factor_vel)) * factor_cat, 1)
        proporcion_hsr = np.clip(0.08 + (densidad_sprints * 0.25), 0.05, 0.30)
        distancia_hsr = round((distancia * 1000) * proporcion_hsr, 1)
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

    elif cat_limpia == "Salida a correr":
        densidad_sprints = 0.0
        vel_efectiva = round(60.0 / ritmo, 1) if ritmo > 0 else 0.0
        factor_ritmo = np.clip(12.0 / vel_efectiva, 0.7, 1.5) if vel_efectiva > 0 else 1.0
        carga_mecanica = round((distancia * 35.0) / factor_ritmo, 1)
        distancia_hsr = round((distancia * 1000) * 0.25, 1) if (0 < ritmo <= 4.30) else 0.0
        eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0

    elif cat_limpia == "Entrenamiento extra":
        densidad_sprints = round(sprints / duracion, 2) if (duracion > 0 and sprints > 0) else 0.0
        if distancia > 0:
            carga_mecanica = round((distancia * 38.0) + (sprints * 12.0), 1)
            distancia_hsr = round((distancia * 1000) * 0.12, 1)
            eficiencia_cv = round((distancia * 1000) / fc_prom, 2) if fc_prom > 0 else 0.0
        else:
            carga_mecanica = round(carga_srpe * 0.50, 1)
            distancia_hsr = 0.0
            eficiencia_cv = 0.0

    else:  # Entrenamiento de fuerza
        densidad_sprints = 0.0
        distancia_hsr = 0.0
        eficiencia_cv = 0.0
        carga_mecanica = round(carga_srpe * 0.45, 1)

    return {
        "Carga sRPE": carga_srpe,
        "Carga TRIMP": carga_trimp,
        "Carga Mecánica": carga_mecanica,
        "Eficiencia CV": eficiencia_cv,
        "Densidad Sprints (sp/min)": densidad_sprints,
        "Distancia HSR Est (m)": distancia_hsr
    }

def recalcular_historial_jugador(df_completo, jugador, nueva_fc_max, nueva_fc_rep):
    df_upd = df_completo.copy()
    mask = df_upd["Jugador"] == jugador
    for idx in df_upd[mask].index:
        row = df_upd.loc[idx]
        cat_limpia = rescatar_categoria_fila(row)
        nuevas_m = calcular_metricas_sesion(
            cat_limpia=cat_limpia,
            duracion=float(row.get("Duración (min)", 0) or 0),
            esfuerzo=float(row.get("Esfuerzo (1-10)", 0) or 0),
            distancia=float(row.get("Distancia (km)", 0) or 0),
            vel_max=float(row.get("Velocidad Máx (km/h)", 0) or 0),
            ritmo=float(row.get("Ritmo Medio (min/km)", 0) or 0),
            sprints=int(row.get("Sprints", 0) or 0),
            cadencia=int(row.get("Cadencia (spm)", 0) or 0),
            fc_prom=float(row.get("FC Promedio (bpm)", 0) or 0),
            fc_max_p=nueva_fc_max,
            fc_rep_p=nueva_fc_rep
        )
        df_upd.at[idx, "FC Máx Perfil"] = int(nueva_fc_max)
        df_upd.at[idx, "FC Reposo Perfil"] = int(nueva_fc_rep)
        df_upd.at[idx, "Tipo Sesión"] = cat_limpia
        for k, v in nuevas_m.items():
            df_upd.at[idx, k] = v
    return df_upd

# -------------------------------------------------------------------------
# 4. CONEXIÓN Y PERSISTENCIA CON GITHUB
# -------------------------------------------------------------------------
def github_config_valida():
    return "github" in st.secrets and "token" in st.secrets["github"] and "repo" in st.secrets["github"]

def cargar_datos_github():
    if not github_config_valida():
        if os.path.exists(DB_FILE):
            return normalizar_dataframe(pd.read_excel(DB_FILE, engine="openpyxl")), "local"
        return pd.DataFrame(columns=COLUMNAS_DB), "vacio"

    token = st.secrets["github"]["token"]
    repo = st.secrets["github"]["repo"]
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}

    try:
        r = requests.get(url, headers=headers, timeout=12)
        if r.status_code == 200:
            contenido_b64 = r.json()["content"]
            bytes_excel = base64.b64decode(contenido_b64)
            with open(DB_FILE, "wb") as f:
                f.write(bytes_excel)
            df = pd.read_excel(io.BytesIO(bytes_excel), engine="openpyxl")
            return normalizar_dataframe(df), "github_ok"
        elif r.status_code == 404:
            return pd.DataFrame(columns=COLUMNAS_DB), "github_nuevo"
        else:
            return pd.DataFrame(columns=COLUMNAS_DB), f"error_{r.status_code}"
    except Exception as e:
        if os.path.exists(DB_FILE):
            return normalizar_dataframe(pd.read_excel(DB_FILE, engine="openpyxl")), "local_fallback"
        return pd.DataFrame(columns=COLUMNAS_DB), f"error_red: {e}"

def guardar_datos_github(df, mensaje_commit="Actualizar registros Soccer Buddy LITE"):
    df_guardar = df.copy()
    if not df_guardar.empty:
        df_guardar["Fecha"] = pd.to_datetime(df_guardar["Fecha"]).dt.strftime("%Y-%m-%d")
    df_guardar.to_excel(DB_FILE, index=False, engine="openpyxl")

    if not github_config_valida():
        return True, "Guardado localmente (sin GitHub Secrets)."

    token = st.secrets["github"]["token"]
    repo = st.secrets["github"]["repo"]
    url = f"https://api.github.com/repos/{repo}/contents/{DB_FILE}"
    headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github.v3+json"}

    try:
        sha = None
        r_get = requests.get(url, headers=headers, timeout=12)
        if r_get.status_code == 200:
            sha = r_get.json().get("sha")

        buffer = io.BytesIO()
        df_guardar.to_excel(buffer, index=False, engine="openpyxl")
        b64_content = base64.b64encode(buffer.getvalue()).decode("utf-8")

        payload = {"message": mensaje_commit, "content": b64_content}
        if sha:
            payload["sha"] = sha

        r_put = requests.put(url, headers=headers, json=payload, timeout=15)
        if r_put.status_code in [200, 201]:
            return True, "☁️ Sincronizado en GitHub"
        return False, f"Error GitHub ({r_put.status_code}): {r_put.text}"
    except Exception as e:
        return False, f"Error de conexión con GitHub: {e}"

def normalizar_dataframe(df):
    if df.empty:
        return pd.DataFrame(columns=COLUMNAS_DB)

    if "Tipo Sesion" in df.columns and "Tipo Sesión" not in df.columns:
        df["Tipo Sesión"] = df["Tipo Sesion"]
    if "Categoria" in df.columns and "Tipo Sesión" not in df.columns:
        df["Tipo Sesión"] = df["Categoria"]

    for col in COLUMNAS_DB:
        if col not in df.columns:
            if col == "Jugador":
                df[col] = JUGADORES_INICIALES[0]
            elif col == "FC Máx Perfil":
                df[col] = FC_MAX_DEFAULT
            elif col == "FC Reposo Perfil":
                df[col] = FC_REPOSO_DEFAULT
            elif col in ["Fecha", "Tipo Sesión"]:
                df[col] = ""
            else:
                df[col] = 0.0

    df["Jugador"] = df["Jugador"].fillna(JUGADORES_INICIALES[0]).astype(str).str.strip()
    df.loc[df["Jugador"].isin(["", "nan", "None"]), "Jugador"] = JUGADORES_INICIALES[0]

    df["FC Máx Perfil"] = pd.to_numeric(df["FC Máx Perfil"], errors="coerce").fillna(FC_MAX_DEFAULT).astype(int)
    df["FC Reposo Perfil"] = pd.to_numeric(df["FC Reposo Perfil"], errors="coerce").fillna(FC_REPOSO_DEFAULT).astype(int)

    df["Fecha"] = pd.to_datetime(df["Fecha"], errors="coerce")
    df = df.dropna(subset=["Fecha"]).copy()
    df["Tipo Sesión"] = df.apply(rescatar_categoria_fila, axis=1)
    return df[COLUMNAS_DB].reset_index(drop=True)

# -------------------------------------------------------------------------
# 5. CÁLCULO DE INDICADORES ACWR PROGRESIVO (CALIBRACIÓN + 28 DÍAS)
# -------------------------------------------------------------------------
def analizar_fatiga_jugador(df_jugador):
    df_j = df_jugador.sort_values(by="Fecha").reset_index(drop=True)
    ultima_fecha = df_j["Fecha"].max()
    primera_fecha = df_j["Fecha"].min()

    # Días reales desde el primer registro hasta el último
    dias_transcurridos = max((ultima_fecha - primera_fecha).days + 1, 1)
    sesiones_activas = int((df_j["Tipo Sesión"] != "Descanso / Movilidad").sum())

    df_diario = df_j.groupby("Fecha", as_index=False).agg({
        "Carga TRIMP": "sum",
        "Carga Mecánica": "sum",
        "Carga sRPE": "sum"
    })

    # Ventana real disponible (máximo 28 días)
    dias_ventana = min(dias_transcurridos, 28)
    fechas_ventana = pd.date_range(end=ultima_fecha, periods=dias_ventana, freq="D")
    df_ventana = pd.DataFrame({"Fecha": fechas_ventana}).merge(df_diario, on="Fecha", how="left").fillna(0.0)

    # Carga aguda (últimos 7 días reales disponibles)
    df_7d = df_ventana.tail(min(7, dias_ventana))
    aguda_trimp = df_7d["Carga TRIMP"].sum()
    aguda_mec = df_7d["Carga Mecánica"].sum()

    # Monotonía y tensión sobre los días reales de la semana actual (mínimo 2 días para desviación)
    cargas_7d = df_7d["Carga sRPE"]
    media_7d = cargas_7d.mean()
    std_7d = cargas_7d.std(ddof=0)
    monotonia = round(media_7d / std_7d, 2) if (std_7d > 0 and len(cargas_7d) >= 2) else 0.0
    tension = round(cargas_7d.sum() * monotonia, 0)

    # FASE 1: CALIBRACIÓN INICIAL (< 7 días de historial o < 3 sesiones activas)
    # Evita falsos positivos de "Peligro" cuando apenas llevas 1 partido y 1 descanso
    if dias_transcurridos < 7 or sesiones_activas < 3:
        acwr_cv = 1.00
        acwr_mec = 1.00
        semanas_reales = round(dias_transcurridos / 7.0, 1)
        estado = "CALIBRANDO BASE INICIAL"
        color = "#1f618d"
        rec = (
            f"Llevas {sesiones_activas} sesion(es) activa(s) en {dias_transcurridos} dia(s). "
            "El semaforo esta en calibracion para evitar falsas alertas de sobrecarga. "
            "Completa al menos 7 dias y 3 sesiones activas para activar el ratio de 28 dias."
        )
    else:
        # FASE 2 Y 3: PROGRESIÓN REAL (7 a 28 días)
        # Promedio diario crónico ajustado a días reales transcurridos vs promedio diario agudo (7 días)
        prom_diario_agudo_cv = aguda_trimp / 7.0
        prom_diario_cronico_cv = df_ventana["Carga TRIMP"].sum() / float(dias_ventana)
        acwr_cv = round(prom_diario_agudo_cv / prom_diario_cronico_cv, 2) if prom_diario_cronico_cv > 0 else 0.0

        prom_diario_agudo_mec = aguda_mec / 7.0
        prom_diario_cronico_mec = df_ventana["Carga Mecánica"].sum() / float(dias_ventana)
        acwr_mec = round(prom_diario_agudo_mec / prom_diario_cronico_mec, 2) if prom_diario_cronico_mec > 0 else 0.0

        semanas_reales = round(dias_ventana / 7.0, 1)
        acwr_max = max(acwr_cv, acwr_mec)

        if acwr_max < 0.8:
            estado = "BAJO (Sub-entrenamiento / Descarga)"
            color = "#2980b9"
            rec = "Carga aguda baja respecto a tu promedio reciente. Buen estado de frescura o descarga."
        elif acwr_max <= 1.3:
            estado = "OPTIMO (Zona Dulce)"
            color = "#27ae60"
            rec = "Equilibrio ideal entre futbol, carrera, fuerza y descanso. Riesgo minimo de lesion."
        elif acwr_max <= 1.5:
            estado = "MODERADO (Alerta de Fatiga)"
            color = "#d4ac0d"
            rec = "Incremento notable de carga semanal. Prioriza sueno, hidratacion y dias de movilidad."
        else:
            estado = "PELIGRO (Alto Riesgo de Lesion)"
            color = "#c0392b"
            rec = "Pico brusco de carga aguda frente a tu base acumulada. Incluye un dia de descanso/movilidad."

    return {
        "acwr_cv": acwr_cv,
        "acwr_mec": acwr_mec,
        "aguda_trimp": round(aguda_trimp, 1),
        "aguda_mec": round(aguda_mec, 1),
        "monotonia": monotonia,
        "tension": int(tension),
        "semanas_reales": semanas_reales,
        "dias_transcurridos": dias_transcurridos,
        "sesiones_activas": sesiones_activas,
        "estado": estado,
        "color": color,
        "recomendacion": rec,
        "df_diario": df_diario
    }

# -------------------------------------------------------------------------
# 6. GENERADOR DE REPORTE PDF INDIVIDUALIZADO (DISEÑO EJECUTIVO COMPLETO)
# -------------------------------------------------------------------------
def buscar_archivo_logo():
    posibles = ["logo_lite.png", "logo_lite.jpg", "logo_lite.jpeg", "logo.png", "logo.jpg"]
    for p in posibles:
        if os.path.exists(p):
            return p
    return None

def generar_pdf_jugador(jugador, fc_max_p, fc_rep_p, df_j, stats):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    # --- ENCABEZADO INSTITUCIONAL ---
    pdf.set_fill_color(3, 23, 17)
    pdf.rect(0, 0, 210, 32, "F")
    pdf.set_fill_color(46, 204, 113)
    pdf.rect(0, 32, 210, 1.5, "F")

    ruta_logo = buscar_archivo_logo()
    x_titulo = 12
    if ruta_logo:
        try:
            pdf.image(ruta_logo, x=10, y=5, h=22)
            x_titulo = 36
        except Exception:
            x_titulo = 12
    else:
        # Emblema vectorial verde si no existe imagen en disco
        pdf.set_fill_color(13, 66, 52)
        pdf.set_draw_color(46, 204, 113)
        pdf.rect(10, 6, 20, 20, "FD")
        pdf.set_xy(10, 12)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(46, 204, 113)
        pdf.cell(20, 8, "SB PRO", align="C")
        x_titulo = 34

    pdf.set_xy(x_titulo, 7)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_text_color(245, 242, 235)
    pdf.cell(0, 7, f"SOCCER BUDDY LITE PRO | {limpiar_texto_pdf(jugador).upper()}", ln=True)

    pdf.set_x(x_titulo)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(46, 204, 113)
    fecha_str = ahora_cr().strftime("%d/%m/%Y %H:%M")
    pdf.cell(0, 5, f"REPORTE FISIOLOGICO Y CONTROL DE CARGAS  |  Emitido: {fecha_str} (CR)", ln=True)

    pdf.set_x(x_titulo)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(210, 215, 212)
    pdf.cell(0, 5, f"Perfil Cardiaco -> FC Maxima: {fc_max_p} bpm  |  FC Reposo: {fc_rep_p} bpm  |  Historial: {stats['dias_transcurridos']} dias", ln=True)

    # --- SECCIÓN 1: TARJETAS RESUMEN DE MÉTRICAS CLAVE ---
    pdf.set_y(38)
    pdf.set_text_color(15, 35, 28)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "1. RESUMEN EJECUTIVO DE RENDIMIENTO Y FATIGA", ln=True)

    # 4 Tarjetas KPI
    y_cards = pdf.get_y() + 1
    card_w = 45.5
    card_h = 18
    gap = 2.6
    kpis_pdf = [
        ("ACWR CV / MEC", f"{stats['acwr_cv']} / {stats['acwr_mec']}", "Ratio Aguda:Cronica"),
        ("CARGA AGUDA (7D)", f"{stats['aguda_trimp']} TRIMP", f"Mec: {stats['aguda_mec']} UA"),
        ("MONOTONIA / TENSION", f"{stats['monotonia']} / {stats['tension']}", "Indice de variabilidad"),
        ("SESIONES REGISTRADAS", f"{len(df_j)} TOTAL", f"{stats['sesiones_activas']} activas")
    ]

    for i, (tit_c, val_c, sub_c) in enumerate(kpis_pdf):
        x_c = 10 + i * (card_w + gap)
        pdf.set_fill_color(242, 247, 245)
        pdf.set_draw_color(180, 205, 195)
        pdf.rect(x_c, y_cards, card_w, card_h, "FD")

        pdf.set_xy(x_c + 2, y_cards + 2)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(80, 100, 92)
        pdf.cell(card_w - 4, 4, tit_c, align="C")

        pdf.set_xy(x_c + 2, y_cards + 6.5)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(13, 66, 52)
        pdf.cell(card_w - 4, 5.5, val_c, align="C")

        pdf.set_xy(x_c + 2, y_cards + 12.5)
        pdf.set_font("Helvetica", "", 6.8)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(card_w - 4, 4, sub_c, align="C")

    # Caja de Diagnóstico
    y_diag = y_cards + card_h + 3
    pdf.set_fill_color(235, 243, 240)
    pdf.set_draw_color(30, 126, 98)
    pdf.rect(10, y_diag, 190, 18, "FD")
    pdf.set_xy(13, y_diag + 2)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_text_color(3, 23, 17)
    pdf.cell(0, 5, f"ESTADO ACTUAL DEL SEMAFORO: {limpiar_texto_pdf(stats['estado'])}", ln=True)

    pdf.set_x(13)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(40, 40, 40)
    pdf.multi_cell(184, 4.3, limpiar_texto_pdf(stats["recomendacion"]))

    # --- SECCIÓN 2: GRÁFICOS ---
    pdf.set_y(y_diag + 21)
    pdf.set_text_color(15, 35, 28)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "2. ANALISIS GRAFICO DE CARGAS MULTIDEPORTE", ln=True)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8.2, 4.8), dpi=150)
    fig.patch.set_facecolor("white")

    df_d = stats["df_diario"].tail(14)
    fechas_lbl = df_d["Fecha"].dt.strftime("%d/%m").tolist()
    ax1.bar(fechas_lbl, df_d["Carga TRIMP"], color="#27ae60", alpha=0.85, label="Carga Cardiovascular (TRIMP)")
    ax1.plot(fechas_lbl, df_d["Carga Mecánica"], color="#d35400", marker="o", linewidth=2, label="Carga Mecanica / GPS")
    ax1.set_title("Evolucion Diaria: Cardiovascular vs. Mecanica", fontsize=9.5, fontweight="bold")
    ax1.set_ylabel("Unidades (UA)", fontsize=8)
    ax1.legend(fontsize=7.5, loc="upper left")
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.tick_params(axis="x", rotation=25, labelsize=7.5)

    df_cat = df_j[df_j["Tipo Sesión"] != "Descanso / Movilidad"].copy()
    if df_cat.empty:
        df_cat = df_j.copy()
    df_cat["CatLimpia"] = df_cat["Tipo Sesión"].apply(limpiar_texto_pdf)
    res_cat = df_cat.groupby("CatLimpia", as_index=False)[["Carga TRIMP", "Carga Mecánica"]].sum()

    x_idx = np.arange(len(res_cat))
    ancho = 0.35
    ax2.bar(x_idx - ancho/2, res_cat["Carga TRIMP"], width=ancho, color="#0d4234", label="TRIMP Acumulado")
    ax2.bar(x_idx + ancho/2, res_cat["Carga Mecánica"], width=ancho, color="#2ecc71", label="Carga Mecanica Acumulada")
    ax2.set_xticks(x_idx)
    ax2.set_xticklabels(res_cat["CatLimpia"].tolist(), fontsize=7.5, rotation=10)
    ax2.set_title("Carga Acumulada por Disciplina Activa", fontsize=9.5, fontweight="bold")
    ax2.set_ylabel("Carga Total (UA)", fontsize=8)
    ax2.legend(fontsize=7.5, loc="upper left")
    ax2.grid(axis="y", linestyle="--", alpha=0.4)

    plt.tight_layout(pad=1.2)
    img_buf = io.BytesIO()
    fig.savefig(img_buf, format="png")
    plt.close(fig)
    img_buf.seek(0)

    pdf.image(img_buf, x=10, y=pdf.get_y() + 1, w=190)

    # --- PÁGINA 2: TABLA DETALLADA DE DATOS ---
    pdf.add_page()
    pdf.set_fill_color(3, 23, 17)
    pdf.rect(0, 0, 210, 16, "F")
    pdf.set_xy(10, 4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(245, 242, 235)
    pdf.cell(0, 8, f"3. BITACORA DETALLADA DE SESIONES - {limpiar_texto_pdf(jugador).upper()} ({len(df_j)} REGISTROS)", ln=True)

    pdf.set_y(21)
    headers = ["Fecha", "Categoria", "Min", "RPE", "Dist", "Vel/Ritmo", "Spr", "FC Pro", "sRPE", "TRIMP", "C.Mec"]
    anchos = [21, 45, 11, 10, 13, 22, 10, 14, 14, 15, 15]

    pdf.set_fill_color(13, 66, 52)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.5)
    for h, w in zip(headers, anchos):
        pdf.cell(w, 7, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.3)
    df_tabla = df_j.sort_values(by="Fecha", ascending=False)

    for idx_r, (_, r) in enumerate(df_tabla.iterrows()):
        es_descanso = (r["Tipo Sesión"] == "Descanso / Movilidad")
        if es_descanso:
            pdf.set_fill_color(230, 242, 250)
        elif idx_r % 2 == 1:
            pdf.set_fill_color(244, 247, 246)
        else:
            pdf.set_fill_color(255, 255, 255)

        cat_txt = limpiar_texto_pdf(r["Tipo Sesión"])[:25]
        dist_txt = f"{r['Distancia (km)']:.1f}" if r["Distancia (km)"] > 0 else "-"
        spr_txt = str(int(r["Sprints"])) if r["Sprints"] > 0 else "-"
        fc_txt = str(int(r["FC Promedio (bpm)"])) if r["FC Promedio (bpm)"] > 0 else "-"
        rpe_txt = "0" if es_descanso else str(int(r["Esfuerzo (1-10)"]))

        if r["Tipo Sesión"] == "Salida a correr" and r.get("Ritmo Medio (min/km)", 0) > 0:
            vel_txt = f"{r['Ritmo Medio (min/km)']:.2f} m/k"
        elif r.get("Velocidad Máx (km/h)", 0) > 0:
            vel_txt = f"{r['Velocidad Máx (km/h)']:.1f} km/h"
        else:
            vel_txt = "-"

        fila_vals = [
            pd.to_datetime(r["Fecha"]).strftime("%Y-%m-%d"),
            cat_txt,
            str(int(r["Duración (min)"])),
            rpe_txt,
            dist_txt,
            vel_txt,
            spr_txt,
            fc_txt,
            f"{r['Carga sRPE']:.0f}",
            f"{r['Carga TRIMP']:.1f}",
            f"{r['Carga Mecánica']:.1f}"
        ]
        for val, w in zip(fila_vals, anchos):
            align = "L" if w == 45 else "C"
            pdf.cell(w, 6.2, val, border=1, align=align, fill=True)
        pdf.ln()

    return bytes(pdf.output())

# -------------------------------------------------------------------------
# 7. CARGA INICIAL DE DATOS
# -------------------------------------------------------------------------
if "df_historial" not in st.session_state:
    df_cargado, estado_sync = cargar_datos_github()
    st.session_state["df_historial"] = df_cargado
    st.session_state["estado_sync"] = estado_sync

if "jugadores_custom" not in st.session_state:
    st.session_state["jugadores_custom"] = []

if "fc_perfiles_session" not in st.session_state:
    st.session_state["fc_perfiles_session"] = {}

df_global = st.session_state["df_historial"]

jugadores_en_db = df_global["Jugador"].dropna().unique().tolist() if not df_global.empty else []
lista_jugadores = []
for j in JUGADORES_INICIALES + jugadores_en_db + st.session_state["jugadores_custom"]:
    j_clean = str(j).strip()
    if j_clean and j_clean not in lista_jugadores:
        lista_jugadores.append(j_clean)

# -------------------------------------------------------------------------
# 8. BARRA LATERAL: PERFIL DE JUGADOR, FC INDIVIDUAL Y REGISTRO
# -------------------------------------------------------------------------
with st.sidebar:
    ruta_logo_sb = buscar_archivo_logo()
    if ruta_logo_sb:
        st.image(ruta_logo_sb, use_container_width=True)

    st.markdown("### 👤 Perfil del Jugador")
    jugador_activo = st.selectbox("Jugador Activo", lista_jugadores, index=0)

    df_jugador_prev = df_global[df_global["Jugador"] == jugador_activo]
    if jugador_activo in st.session_state["fc_perfiles_session"]:
        fc_max_actual, fc_rep_actual = st.session_state["fc_perfiles_session"][jugador_activo]
    elif not df_jugador_prev.empty:
        fc_max_actual = int(df_jugador_prev.iloc[-1]["FC Máx Perfil"])
        fc_rep_actual = int(df_jugador_prev.iloc[-1]["FC Reposo Perfil"])
    else:
        fc_max_actual = FC_MAX_DEFAULT
        fc_rep_actual = FC_REPOSO_DEFAULT

    with st.expander(f"❤️ Zonas Cardíacas de {jugador_activo}", expanded=False):
        c_fc1, c_fc2 = st.columns(2)
        fc_max_input = c_fc1.number_input("FC Máx (bpm)", min_value=120, max_value=230, value=fc_max_actual, key=f"fcmax_{jugador_activo}")
        fc_rep_input = c_fc2.number_input("FC Reposo (bpm)", min_value=35, max_value=110, value=fc_rep_actual, key=f"fcrep_{jugador_activo}")
        st.session_state["fc_perfiles_session"][jugador_activo] = (int(fc_max_input), int(fc_rep_input))

        if not df_jugador_prev.empty:
            if st.button(f"🔄 Recalcular historial de {jugador_activo}", help="Actualiza el TRIMP y ACWR de todas las sesiones pasadas con esta FC Máx/Reposo"):
                df_recalculado = recalcular_historial_jugador(df_global, jugador_activo, int(fc_max_input), int(fc_rep_input))
                st.session_state["df_historial"] = df_recalculado
                ok, msg = guardar_datos_github(df_recalculado, f"Recalcular FC historial de {jugador_activo}")
                if ok:
                    st.success(f"Historial de {jugador_activo} recalculado.")
                    st.rerun()
                else:
                    st.error(msg)

    with st.expander("➕ Agregar nuevo jugador", expanded=False):
        nuevo_jugador = st.text_input("Nombre del nuevo jugador", placeholder="Ej: Carlos")
        c_nj1, c_nj2 = st.columns(2)
        nj_fc_max = c_nj1.number_input("FC Máx inicial", min_value=120, max_value=230, value=195, key="nj_max")
        nj_fc_rep = c_nj2.number_input("FC Reposo inicial", min_value=35, max_value=110, value=58, key="nj_rep")
        if st.button("Crear Perfil"):
            nombre_limpio = nuevo_jugador.strip().title()
            if nombre_limpio and nombre_limpio not in lista_jugadores:
                st.session_state["jugadores_custom"].append(nombre_limpio)
                st.session_state["fc_perfiles_session"][nombre_limpio] = (int(nj_fc_max), int(nj_fc_rep))
                st.success(f"Perfil '{nombre_limpio}' agregado.")
                st.rerun()
            elif nombre_limpio in lista_jugadores:
                st.warning("Ese jugador ya existe en la lista.")

    st.divider()
    st.markdown(f"### 📝 Nueva Sesión ({jugador_activo})")

    categoria_sel = st.selectbox("Categoría de Entrenamiento", CATEGORIAS)
    cat_limpia_sel = MAPA_CATEGORIAS_LIMPIAS[categoria_sel]

    with st.form("form_multideporte", clear_on_submit=True):
        fecha_ses = st.date_input("Fecha", ahora_cr().date())

        distancia = 0.0
        vel_max = 0.0
        ritmo = 0.0
        sprints = 0
        cadencia = 0
        fc_prom = 0
        fc_max_ses = 0
        calorias = 0

        if cat_limpia_sel == "Descanso / Movilidad":
            st.info("🧘 Día de recuperación activa: estiramiento y movilidad articular. **Genera 0 de carga** y ayuda a descargar el ACWR.")
            duracion = st.number_input("Duración Movilidad/Estiramiento (min)", min_value=0, max_value=180, value=20)
            esfuerzo = 0

        else:
            duracion = st.number_input("Duración Total (min)", min_value=5, max_value=300, value=60)
            esfuerzo = st.slider("Esfuerzo Percibido (RPE 1-10)", 1, 10, 7)

            if cat_limpia_sel in ["Entrenamiento de Futbol", "Partido futbol 11", "Partido futbol 5"]:
                st.caption("📡 Datos App Pitch Pulse (Apple Watch)")
                distancia = st.number_input("Distancia Total (km)", min_value=0.0, max_value=25.0, value=5.5, step=0.1)
                vel_max = st.number_input("Velocidad Máxima (km/h)", min_value=0.0, max_value=42.0, value=25.0, step=0.5)
                sprints = st.number_input("Sprints Realizados", min_value=0, max_value=120, value=14)

            elif cat_limpia_sel == "Salida a correr":
                st.caption("⌚ Datos App Entreno (Apple Watch)")
                distancia = st.number_input("Distancia Total (km)", min_value=0.1, max_value=45.0, value=5.0, step=0.1)
                ritmo = st.number_input("Ritmo Medio (min/km)", min_value=2.0, max_value=15.0, value=5.15, step=0.05)
                cadencia = st.number_input("Cadencia Media (spm)", min_value=0, max_value=240, value=168)

            elif cat_limpia_sel == "Entrenamiento extra":
                st.caption("⚡ Datos Entrenamiento Extra (opcional distancia/sprints)")
                distancia = st.number_input("Distancia Total (km, 0 si no aplica)", min_value=0.0, max_value=30.0, value=0.0, step=0.1)
                sprints = st.number_input("Sprints Realizados (0 si no aplica)", min_value=0, max_value=120, value=0)

            else:
                st.caption("⌚ Datos App Entreno - Fuerza (Apple Watch)")

            st.caption(f"❤️ Datos Cardíacos (FC Máx: {fc_max_input} | Rep: {fc_rep_input})")
            fc_prom = st.number_input("FC Promedio (bpm)", min_value=50, max_value=220, value=150)
            fc_max_ses = st.number_input("FC Máxima Sesión (bpm)", min_value=60, max_value=230, value=180)
            calorias = st.number_input("Calorías Activas (kcal)", min_value=0, max_value=3000, value=520)

        guardar_btn = st.form_submit_button(f"💾 Guardar en perfil de {jugador_activo}")

        if guardar_btn:
            metricas = calcular_metricas_sesion(
                cat_limpia_sel, duracion, esfuerzo, distancia, vel_max,
                ritmo, sprints, cadencia, fc_prom, fc_max_input, fc_rep_input
            )
            nueva_fila = {
                "Jugador": jugador_activo,
                "FC Máx Perfil": int(fc_max_input),
                "FC Reposo Perfil": int(fc_rep_input),
                "Fecha": pd.to_datetime(fecha_ses),
                "Tipo Sesión": cat_limpia_sel,
                "Duración (min)": int(duracion),
                "Esfuerzo (1-10)": int(esfuerzo),
                "Distancia (km)": round(float(distancia), 2),
                "Velocidad Máx (km/h)": round(float(vel_max), 1),
                "Ritmo Medio (min/km)": round(float(ritmo), 2),
                "Sprints": int(sprints),
                "Cadencia (spm)": int(cadencia),
                "FC Promedio (bpm)": int(fc_prom),
                "FC Máxima (bpm)": int(fc_max_ses),
                "Calorías Activas (kcal)": int(calorias),
                **metricas
            }
            df_actualizado = pd.concat([df_global, pd.DataFrame([nueva_fila])], ignore_index=True)
            df_actualizado = normalizar_dataframe(df_actualizado)
            st.session_state["df_historial"] = df_actualizado

            ok, msg = guardar_datos_github(df_actualizado, f"Nueva sesion {jugador_activo}: {cat_limpia_sel}")
            if ok:
                st.success(f"Sesión guardada para {jugador_activo}.")
                st.rerun()
            else:
                st.error(msg)

    st.divider()
    estado = st.session_state.get("estado_sync", "")
    if estado == "github_ok":
        st.caption("☁️ Sincronizado con GitHub")
    elif estado == "github_nuevo":
        st.caption("☁️ Listo para crear Excel en GitHub")
    else:
        st.caption(f"⚠️ Estado almacenamiento: {estado}")

# -------------------------------------------------------------------------
# 9. CUERPO PRINCIPAL (FILTRADO ESTRICTAMENTE POR JUGADOR ACTIVO)
# -------------------------------------------------------------------------
df_jugador = df_global[df_global["Jugador"] == jugador_activo].copy()

col_tit, col_pdf = st.columns([3, 1])
with col_tit:
    st.title(f"⚽ Soccer Buddy LITE — {jugador_activo}")
    st.caption(f"Panel Individual Multideporte | FC Máx: {fc_max_input} bpm • FC Reposo: {fc_rep_input} bpm")

if not df_jugador.empty:
    stats = analizar_fatiga_jugador(df_jugador)

    with col_pdf:
        st.write("")
        pdf_bytes = generar_pdf_jugador(jugador_activo, fc_max_input, fc_rep_input, df_jugador, stats)
        st.download_button(
            label=f"📄 Descargar PDF ({jugador_activo})",
            data=pdf_bytes,
            file_name=f"Reporte_SoccerBuddy_{limpiar_texto_pdf(jugador_activo)}_{ahora_cr().strftime('%Y%m%d')}.pdf",
            mime="application/pdf"
        )

    # Banner Semáforo ACWR
    st.markdown(f"""
        <div style="background-color:{stats['color']}; padding:18px; border-radius:10px; text-align:center; margin-bottom:14px;">
            <h2 style="color:white !important; margin:0;">ACWR Cardiovascular: {stats['acwr_cv']} &nbsp;|&nbsp; ACWR Mecánico: {stats['acwr_mec']}</h2>
            <h4 style="color:white !important; margin:6px 0 0 0;">{stats['estado']} (Historial: {stats['dias_transcurridos']} días / {stats['sesiones_activas']} sesiones activas)</h4>
        </div>
    """, unsafe_allow_html=True)
    st.info(f"🛡️ **Diagnóstico para {jugador_activo}:** {stats['recomendacion']}")

    # KPIs de Prevención de Lesiones
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Carga Aguda CV (7d)", f"{stats['aguda_trimp']} TRIMP")
    k2.metric("Carga Aguda Mecánica (7d)", f"{stats['aguda_mec']} UA")
    k3.metric("Monotonía Semanal", f"{stats['monotonia']}", help="Ideal < 1.5. Valores altos indican falta de días de descarga.")
    k4.metric("Tensión (Strain)", f"{stats['tension']} UA")

    st.divider()

    # Gráficos interactivos del jugador
    g1, g2 = st.columns(2)
    with g1:
        st.markdown("#### 📈 Evolución Diaria de Carga")
        df_chart_d = stats["df_diario"].tail(14).copy()
        df_chart_d["Día"] = df_chart_d["Fecha"].dt.strftime("%d/%m")
        st.bar_chart(df_chart_d.set_index("Día")[["Carga TRIMP", "Carga Mecánica"]])

    with g2:
        st.markdown("#### 🏅 Carga Acumulada por Disciplina")
        df_cat_act = df_jugador[df_jugador["Tipo Sesión"] != "Descanso / Movilidad"]
        if df_cat_act.empty:
            df_cat_act = df_jugador
        df_cat_sum = df_cat_act.groupby("Tipo Sesión", as_index=False)[["Carga TRIMP", "Carga Mecánica"]].sum()
        st.bar_chart(df_cat_sum.set_index("Tipo Sesión")[["Carga TRIMP", "Carga Mecánica"]])

    st.divider()

    # Historial y eliminación individual
    st.markdown(f"#### 📋 Historial de Sesiones — {jugador_activo} ({len(df_jugador)} registros)")
    df_vista = df_jugador.sort_values(by="Fecha", ascending=False).copy()
    df_vista["ID_Global"] = df_vista.index
    df_vista["Fecha"] = df_vista["Fecha"].dt.strftime("%Y-%m-%d")

    cols_mostrar = [
        "Fecha", "Tipo Sesión", "Duración (min)", "Esfuerzo (1-10)",
        "Distancia (km)", "Velocidad Máx (km/h)", "Ritmo Medio (min/km)",
        "Sprints", "FC Promedio (bpm)", "Carga sRPE", "Carga TRIMP", "Carga Mecánica"
    ]
    st.dataframe(df_vista[cols_mostrar], use_container_width=True, hide_index=True)

    with st.expander(f"🗑️ Eliminar un registro de {jugador_activo}"):
        opciones_borrar = {
            f"{row['Fecha']} | {row['Tipo Sesión']} ({row['Duración (min)']} min - {row['Carga TRIMP']} TRIMP)": row["ID_Global"]
            for _, row in df_vista.iterrows()
        }
        sel_borrar = st.selectbox("Selecciona la sesión a eliminar", list(opciones_borrar.keys()))
        if st.button("Eliminar Sesión Seleccionada"):
            idx_global_borrar = opciones_borrar[sel_borrar]
            df_sin_fila = df_global.drop(index=idx_global_borrar).reset_index(drop=True)
            st.session_state["df_historial"] = df_sin_fila
            ok, msg = guardar_datos_github(df_sin_fila, f"Eliminar sesion de {jugador_activo}")
            if ok:
                st.success("Registro eliminado correctamente.")
                st.rerun()
            else:
                st.error(msg)
else:
    st.info(f"👋 Aún no hay registros para **{jugador_activo}**. Usa el formulario de la izquierda para agregar su primera sesión o día de descanso.")
