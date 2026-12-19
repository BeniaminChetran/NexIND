# -----------------------------------------
# ---- services/oferte_constants.py
# -----------------------------------------

import os

# Monede & Unități de măsură
MONEDE_DISPONIBILE = ("EUR", "RON")
MONEDA_IMPLICITA = "EUR"
UM_IMPLICITA = "buc"

# Etichete UI & Opțiuni implicite
OPT_FARA_MASINA = "-- Fără mașină --"
OPT_OFERTA_NOUA = 0
LBL_OFERTA_NOUA = "-- Ofertă nouă --"
OPT_ALEGE_PIESA = "-- Alege piesa --"
OPT_TOATE_GRILELE = "Toate grilele"
OPT_FARA_NIVEL = "Fără nivel"
OPT_ALEGE_TARIF = "-- Alege tarif --"
NUME_FISIER_PDF_IMPLICIT = "Oferta.pdf"

# Statusuri ofertă
STATUS_CIORNA = "Ciornă"
STATUS_SALVATA = "Salvată"
STATUS_TRIMISA = "Verificată / Trimisă la client"
STATUS_PDF_EMISA = "Emisă"
STATUS_PDF_REVIZUITA = "Revizuită"

# Tipuri discount
DISC_TIP_PROCENT = "Discount pe total (%)"
DISC_TIP_FIX = "Discount fix"
DISC_TIP_FARA = "Fără discount"

# Coloane editor ofertă
COLS_OFERTA = [
    "Ordine",
    "Descriere",
    "UM",
    "Cantitate",
    "Pret Unitar",
    "Discount (%)",
    "Moneda",
    "Termen livrare",
]

# Fraze gata concepute pentru subsolul ofertei (MENȚIUNI / OBSERVAȚII în PDF)
FRAZE_SUBSOL_OFERTA = [
    "Prețurile nu includ TVA și sunt exprimate în moneda specificată în ofertă.",
    "Termenul de livrare curge de la data confirmării ferme a comenzii (și, după caz, a plății avansului).",
    "Piesele de schimb se aduc pe bază de comandă fermă și nu pot fi returnate.",
    "Garanția pentru piesele furnizate și manopera efectuată este de 12 luni de la punerea în funcțiune, în condiții normale de exploatare.",
    "Costurile de transport și deplasare se facturează conform devizului / distanței dus-întors, dacă nu sunt menționate separat.",
    "Prezenta ofertă este valabilă conform termenului menționat; ulterior, prețurile și termenele de livrare pot fi actualizate.",
    "Eventualele lucrări suplimentare constatate la demontare se vor executa doar cu acordul scris al beneficiarului.",
    "Plata se efectuează prin ordin de plată, în contul menționat pe factură, la cursul BNR din ziua facturării (dacă este cazul).",
]

# Configurare curs valutar & rețea
CURS_BNR_XML_URL = os.getenv("CURS_BNR_XML_URL", "https://www.bnr.ro/nbrfxrates.xml")
CURS_BNR_HTML_URL = os.getenv("CURS_BNR_HTML_URL", "https://www.cursbnr.ro/")
CURS_ECB_API_URL = os.getenv("CURS_ECB_API_URL", "https://api.frankfurter.app/latest?from=EUR&to=RON")
CURS_HTTP_TIMEOUT_SEC = float(os.getenv("CURS_HTTP_TIMEOUT_SEC", "2.5"))
CURS_CACHE_TTL_SEC = int(os.getenv("CURS_CACHE_TTL_SEC", "3600"))
DATE_PAGINA_CACHE_TTL_SEC = int(os.getenv("DATE_PAGINA_CACHE_TTL_SEC", "120"))

HTTP_HEADERS_BROWSER = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/xml,text/xml,text/html,*/*;q=0.8",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
}

# Configurare DB & UI
ISTORIC_OFERTE_LIMIT = 30
CANVAS_WIDTH = 360
CANVAS_HEIGHT = 130
CANVAS_STROKE_WIDTH = 3
CANVAS_STROKE_COLOR = "#0F172A"
CANVAS_BG_COLOR = "#FFFFFF"
CANVAS_FILL_COLOR = "rgba(255, 255, 255, 0)"
CANVAS_INK_THRESHOLD = 250
