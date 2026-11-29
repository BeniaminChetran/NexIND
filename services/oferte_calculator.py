#-------------------------------------------
#-------services/oferte_calculator.py------
#-------------------------------------------


import io
import json
import re
import ssl
from typing import Any
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

from PIL import Image
import pandas as pd

from config.oferte_constants import (
    CANVAS_INK_THRESHOLD,
    CURS_BNR_HTML_URL,
    CURS_BNR_XML_URL,
    CURS_ECB_API_URL,
    CURS_HTTP_TIMEOUT_SEC,
    DISC_TIP_FARA,
    DISC_TIP_FIX,
    DISC_TIP_PROCENT,
    HTTP_HEADERS_BROWSER,
    MONEDA_IMPLICITA,
    OPT_FARA_MASINA,
    UM_IMPLICITA,
)


def _to_float_safe(val: Any) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def fetch_curs_bnr_live() -> float | None:
    """Încearcă sursele valutare rapid (timeout scurt) și returnează cursul EUR/RON sau None."""
    # 1. XML oficial BNR (SSL verificat standard)
    try:
        req = urllib.request.Request(CURS_BNR_XML_URL, headers=HTTP_HEADERS_BROWSER)
        with urllib.request.urlopen(req, timeout=CURS_HTTP_TIMEOUT_SEC) as response:
            root = ET.fromstring(response.read())
            for rate in root.iter("{http://www.bnr.ro/xsd}Rate"):
                if rate.get("currency") == "EUR" and rate.text:
                    return float(rate.text)
    except Exception:
        pass

    # 2. API ECB (Frankfurter) - JSON rapid și stabil
    try:
        req_ecb = urllib.request.Request(CURS_ECB_API_URL, headers=HTTP_HEADERS_BROWSER)
        with urllib.request.urlopen(req_ecb, timeout=CURS_HTTP_TIMEOUT_SEC) as response:
            data = json.loads(response.read().decode("utf-8"))
            ron = data.get("rates", {}).get("RON")
            if ron:
                return float(ron)
    except Exception:
        pass

    # 3. Fallback HTML cursbnr.ro (cu context SSL permisiv doar ca ultimă soluție)
    try:
        ctx = ssl._create_unverified_context()
        req_cb = urllib.request.Request(CURS_BNR_HTML_URL, headers=HTTP_HEADERS_BROWSER)
        with urllib.request.urlopen(req_cb, timeout=CURS_HTTP_TIMEOUT_SEC, context=ctx) as response:
            html = response.read().decode("utf-8", errors="ignore")
            match = re.search(r"1\s*EURO\s*=\s*([0-9]+\.[0-9]{4})\s*Lei", html, re.IGNORECASE)
            if match:
                return float(match.group(1))
    except Exception:
        pass

    return None


def parseaza_moneda_um(moneda_um: str) -> tuple[str, str]:
    raw = str(moneda_um or "").strip()
    if "/" in raw:
        parte_mon, parte_um = raw.split("/", 1)
        return parte_mon.strip().upper(), parte_um.strip() or UM_IMPLICITA
    return raw.upper(), UM_IMPLICITA


def extrage_adaos_firma(firma_obj: dict | None) -> tuple[bool, str, float | None]:
    if not isinstance(firma_obj, dict):
        return False, "Lipsește obiectul firmei selectate.", None

    nume = str(firma_obj.get("nume_firma") or "selectată").strip()
    val = _to_float_safe(firma_obj.get("adaos_comercial"))
    if val is None:
        return False, f"Lipsește sau este invalid «adaos_comercial» pentru firma «{nume}».", None
    if val < 0:
        return False, "Valoarea «adaos_comercial» a firmei nu poate fi negativă.", None
    return True, "", val


def valideaza_si_calculeaza_piesa(
    piesa_catalog: dict,
    cantitate: float,
    adaos_comercial_pct: float | None,
) -> tuple[bool, str, dict[str, Any] | None]:
    if adaos_comercial_pct is None:
        return False, "Lipsește adaosul comercial al firmei.", None

    den_p = str(piesa_catalog.get("denumire") or "").strip()
    if not den_p:
        return False, "Lipsește denumirea piesei selectate.", None

    pret_achiz = _to_float_safe(piesa_catalog.get("pret_achizitie"))
    if pret_achiz is None or pret_achiz <= 0.0:
        return False, f"Lipsește sau este 0 prețul de achiziție pentru piesa «{den_p}».", None

    raw_moneda = str(piesa_catalog.get("valuta_achizitie") or "").strip().upper()
    if not raw_moneda:
        return False, f"Lipsește moneda («valuta_achizitie») pentru piesa «{den_p}».", None

    cant = _to_float_safe(cantitate)
    if cant is None or cant <= 0.0:
        return False, "Cantitatea trebuie să fie mai mare decât 0.", None

    pret_vanzare = round(pret_achiz * (1.0 + float(adaos_comercial_pct) / 100.0), 2)
    cod_p = str(piesa_catalog.get("cod_producator") or piesa_catalog.get("cod_comercial") or "").strip()
    desc_p = f"{den_p} ({cod_p})" if cod_p else den_p

    return True, "", {
        "desc": desc_p,
        "cant": cant,
        "pret_vanzare": pret_vanzare,
        "moneda": raw_moneda,
    }


def converteste_suma_moneda(
    suma: float,
    moneda_sursa: str,
    moneda_tinta: str,
    curs_eur_ron: float | None,
) -> tuple[bool, float]:
    sursa = moneda_sursa.strip().upper()
    tinta = moneda_tinta.strip().upper()
    if sursa == tinta:
        return True, suma
    if curs_eur_ron is None or float(curs_eur_ron) <= 0:
        return False, 0.0
    curs = float(curs_eur_ron)
    if sursa == "EUR" and tinta == "RON":
        return True, suma * curs
    if sursa == "RON" and tinta == "EUR":
        return True, suma / curs
    return False, 0.0


def calculeaza_oferta(
    firma_obj: dict,
    linii_raw: list[dict[str, Any]],
    cota_tva_pct: Any,
    moneda_oferta: str = MONEDA_IMPLICITA,
    discount_pct: float = 0.0,
    discount_val: float = 0.0,
    curs_valutar: float | None = None,
) -> tuple[bool, list[str], dict[str, Any] | None]:
    lipsuri: list[str] = []
    moneda_tinta = str(moneda_oferta or MONEDA_IMPLICITA).strip().upper()

    ok_ad, err_ad, adaos = extrage_adaos_firma(firma_obj)
    if not ok_ad:
        lipsuri.append(err_ad)

    tva_pct = _to_float_safe(cota_tva_pct)
    if tva_pct is None:
        lipsuri.append("Lipsește sau este invalidă cota de TVA (%).")
    elif tva_pct < 0:
        lipsuri.append("Cota de TVA (%) nu poate fi negativă.")

    subtotal = 0.0
    total_discount_repere = 0.0
    monede_diferite: set[str] = set()
    linii_valide: list[dict[str, Any]] = []
    linii_curate_db: list[dict[str, Any]] = []

    for idx, row in enumerate(linii_raw):
        desc = str(row.get("Descriere") or "").strip()
        cant = _to_float_safe(row.get("Cantitate"))
        pret = _to_float_safe(row.get("Pret Unitar"))
        disc_linie = _to_float_safe(row.get("Discount (%)"))
        mon = str(row.get("Moneda") or "").strip().upper()

        # Ignorăm rândurile complet goale
        if not desc and cant is None and pret is None:
            continue

        nr_rand = idx + 1
        rand_ok = True

        if not desc:
            lipsuri.append(f"Rândul {nr_rand}: lipsește «Descriere».")
            rand_ok = False

        if cant is None or cant <= 0:
            lipsuri.append(f"Rândul {nr_rand} ({desc or 'fără descriere'}): «Cantitate» trebuie să fie > 0.")
            rand_ok = False

        if pret is None or pret <= 0:
            lipsuri.append(f"Rândul {nr_rand} ({desc or 'fără descriere'}): «Pret Unitar» trebuie să fie > 0.")
            rand_ok = False

        disc_pct_val = disc_linie if disc_linie is not None else 0.0
        if disc_pct_val < 0 or disc_pct_val > 100:
            lipsuri.append(f"Rândul {nr_rand} ({desc or 'fără descriere'}): «Discount (%)» trebuie să fie între 0 și 100.")
            rand_ok = False

        if not mon:
            lipsuri.append(f"Rândul {nr_rand} ({desc or 'fără descriere'}): lipsește «Moneda».")
            rand_ok = False
        elif mon != moneda_tinta:
            monede_diferite.add(mon)

        if not (rand_ok and cant is not None and pret is not None):
            continue

        ok_conv, pret_conv = converteste_suma_moneda(pret, mon, moneda_tinta, curs_valutar)
        if not ok_conv:
            lipsuri.append(
                f"Rândul {nr_rand} ({desc}): lipsește cursul valutar pentru conversia {mon} -> {moneda_tinta}."
            )
            continue

        pret_conv_r = round(pret_conv, 2)
        val_bruta = round(cant * pret_conv_r, 2)
        val_disc = round(val_bruta * (disc_pct_val / 100.0), 2)
        val_neta = round(val_bruta - val_disc, 2)
        pret_net_unitar = round(pret_conv_r * (1.0 - disc_pct_val / 100.0), 2)

        ordine = int(_to_float_safe(row.get("Ordine")) or nr_rand)
        um = str(row.get("UM") or UM_IMPLICITA).strip() or UM_IMPLICITA
        termen = str(row.get("Termen livrare") or "").strip()

        subtotal += val_neta
        total_discount_repere += val_disc

        linii_valide.append(
            {
                "Nr.": ordine,
                "Descriere": desc,
                "UM": um,
                "Cantitate": cant,
                f"Preț Unitar ({moneda_tinta})": pret_conv_r,
                "Discount (%)": round(disc_pct_val, 2),
                f"Preț Net ({moneda_tinta})": pret_net_unitar,
                f"Valoare ({moneda_tinta})": val_neta,
                "Monedă sursă": mon,
                "Termen livrare": termen,
                "_pret_unitar_conv": pret_conv_r,
                "_pret_net_unitar": pret_net_unitar,
            }
        )

        linii_curate_db.append(
            {
                "Ordine": ordine,
                "Descriere": desc,
                "UM": um,
                "Cantitate": cant,
                "Pret Unitar": round(pret, 2),
                "Discount (%)": round(disc_pct_val, 2),
                "Moneda": mon,
                "Termen livrare": termen,
            }
        )

    if not linii_valide and not lipsuri:
        lipsuri.append("Oferta nu conține nicio linie validă.")

    if monede_diferite and (curs_valutar is None or float(curs_valutar) <= 0):
        msg = (
            f"Există linii în altă monedă decât {moneda_tinta} ({', '.join(sorted(monede_diferite))}) "
            "și lipsește cursul valutar."
        )
        if msg not in lipsuri:
            lipsuri.append(msg)

    if lipsuri or tva_pct is None:
        return False, lipsuri, None

    subtotal = round(subtotal, 2)
    total_discount_repere = round(total_discount_repere, 2)
    disc_pct_total = round(subtotal * max(0.0, float(discount_pct or 0.0)) / 100.0, 2)
    disc_val_fix = max(0.0, round(float(discount_val or 0.0), 2))
    baza = max(0.0, round(subtotal - disc_pct_total - disc_val_fix, 2))
    tva_val = round(baza * (tva_pct / 100.0), 2)
    total_gen = round(baza + tva_val, 2)

    return True, [], {
        "adaos_comercial_pct": adaos,
        "moneda_principala": moneda_tinta,
        "linii_valide": linii_valide,
        "linii_curate_db": linii_curate_db,
        "subtotal": subtotal,
        "discount_repere_val": total_discount_repere,
        "discount_procent_val": disc_pct_total,
        "discount_valoric": disc_val_fix,
        "baza_impozabila": baza,
        "tva_valoare": tva_val,
        "total_general": total_gen,
    }


def construieste_payload_pdf(
    *,
    oferta_id: int | None,
    firma_obj: dict,
    masina_selectata: str,
    data_oferta_str: str,
    disc_pct: float,
    disc_val: float,
    cota_tva: float,
    tot: dict[str, Any],
    curs_valutar: float | None,
    este_revizuita: bool,
    semnatura_png: bytes | None = None,
) -> dict[str, Any]:
    moneda_oferta = tot["moneda_principala"]
    articole_pdf = []

    for lin in tot["linii_valide"]:
        disc_l = float(lin.get("Discount (%)") or 0.0)
        pret_pt_pdf = lin["_pret_net_unitar"] if disc_l > 0 else lin["_pret_unitar_conv"]
        desc_pdf = f"{lin['Descriere']} (disc. {disc_l:g}%)" if disc_l > 0 else lin["Descriere"]

        articole_pdf.append(
            {
                "Ordine": lin["Nr."],
                "Descriere": desc_pdf,
                "UM": lin["UM"],
                "Cantitate": lin["Cantitate"],
                "Pret Unitar": pret_pt_pdf,
                f"Pret Unitar ({moneda_oferta})": pret_pt_pdf,
                "Discount (%)": disc_l,
                "Termen livrare": lin["Termen livrare"],
            }
        )

    if disc_pct > 0:
        tip_disc, val_disc_in = DISC_TIP_PROCENT, float(disc_pct)
    elif disc_val > 0:
        tip_disc, val_disc_in = DISC_TIP_FIX, float(disc_val)
    else:
        tip_disc, val_disc_in = DISC_TIP_FARA, 0.0

    return {
        "id": oferta_id,
        "numar_oferta": oferta_id,
        "data": data_oferta_str,
        "client": str(firma_obj.get("nume_firma") or "").strip(),
        "cui_client": str(firma_obj.get("cui") or "").strip(),
        "reg_com_client": str(firma_obj.get("nr_reg_com") or firma_obj.get("reg_com") or "").strip(),
        "adresa_client": str(firma_obj.get("adresa") or "").strip(),
        "utilaj": masina_selectata if masina_selectata != OPT_FARA_MASINA else "",
        "moneda": moneda_oferta,
        "curs_valutar": float(curs_valutar) if curs_valutar else 0.0,
        "articole": articole_pdf,
        "tip_discount": tip_disc,
        "valoare_discount_input": val_disc_in,
        "valoare_discount": round(tot["discount_procent_val"] + tot["discount_valoric"], 2),
        "cota_tva": float(cota_tva),
        "este_revizuita": este_revizuita,
        "semnatura_emitent_png": semnatura_png,
    }


def construieste_nume_fisier_oferta(
    *,
    nr_oferta: int | str | None,
    nume_firma: str,
    masina: str | None,
    data_str: str,
) -> str:
    def _curata(val: str) -> str:
        s = unicodedata.normalize("NFKD", str(val or "").strip())
        s = "".join(ch for ch in s if not unicodedata.combining(ch))
        return re.sub(r"[^A-Za-z0-9-]+", "", s)

    nr_seg = _curata(str(nr_oferta) if nr_oferta else "noua")
    client_seg = _curata(nume_firma) or "Client"
    masina_curata = str(masina or "").strip()
    masina_seg = _curata(masina_curata) if masina_curata and masina_curata != OPT_FARA_MASINA else ""
    data_seg = _curata(data_str)

    return f"Of{nr_seg}{client_seg}{masina_seg}{data_seg}.pdf"


def extrage_semnatura_png_bytes(canvas_semnatura: Any) -> bytes | None:
    img_arr = getattr(canvas_semnatura, "image_data", None)
    if img_arr is None or getattr(img_arr, "size", 0) == 0:
        return None
    if not (img_arr[:, :, :3] < CANVAS_INK_THRESHOLD).any():
        return None
    buf = io.BytesIO()
    Image.fromarray(img_arr.astype("uint8"), "RGBA").save(buf, format="PNG")
    return buf.getvalue()
