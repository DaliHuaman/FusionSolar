"""Restaura la rama «data» a partir de una copia antigua SIN pisar lo que se guardó después.

Cuándo se usa: la rama «data» fue sobrescrita por una corrida que empezó con la carpeta vacía (ver .github/scripts/traer_data.sh). La copia
buena se recupera por su SHA (GitHub conserva los commits sueltos un tiempo: `git fetch origin <sha>`) o del respaldo .tgz.

Uso (todo en carpetas locales; no toca GitHub):
    python scripts/restaurar_historico.py --viejo carpeta_con_la_copia_buena --nuevo carpeta_con_la_rama_data_actual --salida carpeta_resultado

Reglas de fusión (lo nuevo nunca se pierde y lo viejo tampoco):
  * historico.csv / historico_bess.csv: unión por clave (Fecha_Hora + planta/inversor, o + BESS); en cada archivo, si la clave está en ambos gana lo
    nuevo. Orden cronológico ascendente (como lo anexa run.py).
  * alarmas_historicas.csv: unión por la clave oficial (planta + SN + ID alarma + causa + hora), con `alarmas_historicas.combinar`; nunca se pisa.
  * disponibilidad.csv, bess_carga_descarga.csv: unión por (Fecha, Planta, Inversor) / (Fecha, BESS); gana lo nuevo (viene del portal).
  * energia_exportada.csv: unión por (Planta, Fecha_Hora); si una hora ya fue avisada en la copia vieja se conserva la fecha del aviso
    (para que no se vuelva a avisar), si no gana lo nuevo.
  * *.json de estado: se combinan campo a campo (ver abajo); umbrales.json conserva el historial de cambios de la copia vieja.
  * Indicadores_FusionSolar.xlsx: se parte del Excel viejo, se le agregan las lecturas nuevas con el mismo código de run.py y se recrean las
    hojas derivadas (BESS, BESS carga-descarga, Disponibilidad, Alarma Histórica PL/LC/VES, Energía Exportada kWh, Inicio_Temp).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))


def leer(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def escribir(path: Path, filas: list[dict], columnas: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=columnas, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)


def leer_json(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def escribir_json(path: Path, d: dict) -> None:
    path.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def unir(viejas: list[dict], nuevas: list[dict], clave) -> list[dict]:
    """Unión por clave; si está en ambas gana la nueva. Conserva el orden de aparición (viejas primero)."""
    out: dict = {}
    for f in viejas:
        out[clave(f)] = f
    for f in nuevas:
        out[clave(f)] = f
    return list(out.values())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--viejo", type=Path, required=True, help="carpeta con la copia buena (antes del borrado)")
    ap.add_argument("--nuevo", type=Path, required=True, help="carpeta con la rama data actual (la que se quiere conservar)")
    ap.add_argument("--salida", type=Path, required=True, help="carpeta (nueva) donde se deja el resultado")
    a = ap.parse_args()
    if a.salida.exists() and any(a.salida.iterdir()):
        raise SystemExit(f"{a.salida} no está vacía; usa una carpeta nueva")
    a.salida.mkdir(parents=True, exist_ok=True)

    # el resto de módulos leen estas variables al importarse
    os.environ["HISTORICO_CSV"] = str(a.salida / "historico.csv")
    os.environ["EXCEL_DIR"] = str(a.salida)
    os.environ["EXCEL_NOMBRE"] = "Indicadores_FusionSolar.xlsx"
    os.environ.setdefault("FUSIONSOLAR_STATE", str(a.salida.parent / (a.salida.name + "_estado")))

    from fusionsolar import alarmas_historicas as ah, bess_cd, disponibilidad, energia_exportada, excel_indicadores
    from fusionsolar.common import COLUMNAS, COLUMNAS_BCD, COLUMNAS_BESS, COLUMNAS_DISP, load_config

    v, n, s = a.viejo, a.nuevo, a.salida
    res: dict[str, dict] = {}

    # ---- historico.csv (lecturas de aislamiento cada 30 min)
    hv, hn = leer(v / "historico.csv"), leer(n / "historico.csv")
    h = sorted(unir(hv, hn, lambda f: (f["Fecha_Hora"], f["Planta"], f["Inversor"])), key=lambda f: f["Fecha_Hora"])
    escribir(s / "historico.csv", h, COLUMNAS)
    res["historico.csv"] = {"viejo": len(hv), "nuevo": len(hn), "resultado": len(h)}

    # ---- historico_bess.csv
    bv, bn = leer(v / "historico_bess.csv"), leer(n / "historico_bess.csv")
    b = sorted(unir(bv, bn, lambda f: (f["Fecha_Hora"], f["BESS"])), key=lambda f: f["Fecha_Hora"])
    escribir(s / "historico_bess.csv", b, COLUMNAS_BESS)
    res["historico_bess.csv"] = {"viejo": len(bv), "nuevo": len(bn), "resultado": len(b)}

    # ---- bess_carga_descarga.csv
    cv, cn = leer(v / "bess_carga_descarga.csv"), leer(n / "bess_carga_descarga.csv")
    cd = sorted(unir(cv, cn, lambda f: (f["Fecha"], f["BESS"])), key=lambda f: (f["Fecha"], f["BESS"]))
    escribir(s / "bess_carga_descarga.csv", cd, COLUMNAS_BCD)
    res["bess_carga_descarga.csv"] = {"viejo": len(cv), "nuevo": len(cn), "resultado": len(cd)}

    # ---- disponibilidad.csv
    dv, dn = leer(v / "disponibilidad.csv"), leer(n / "disponibilidad.csv")
    di = sorted(unir(dv, dn, lambda f: (f["Fecha"], f["Planta"], f["Inversor"])), key=lambda f: (f["Fecha"], f["Planta"], f["Inversor"]))
    escribir(s / "disponibilidad.csv", di, COLUMNAS_DISP)
    res["disponibilidad.csv"] = {"viejo": len(dv), "nuevo": len(dn), "resultado": len(di)}
    ed = {**leer_json(v / "disponibilidad_estado.json"), **leer_json(n / "disponibilidad_estado.json")}
    pv, pn = leer_json(v / "disponibilidad_estado.json"), leer_json(n / "disponibilidad_estado.json")
    if pv.get("primer_dato") and pn.get("primer_dato"):
        ed["primer_dato"] = min(pv["primer_dato"], pn["primer_dato"])
    escribir_json(s / "disponibilidad_estado.json", ed)

    # ---- energia_exportada.csv (conserva la fecha del aviso ya enviado)
    ev, en = leer(v / "energia_exportada.csv"), leer(n / "energia_exportada.csv")
    avisadas = {(f["Planta"], f["Fecha_Hora"]): f["Alertado"] for f in ev if f.get("Alertado") not in ("", "relleno", None)}
    en_all = unir(ev, en, lambda f: (f["Planta"], f["Fecha_Hora"]))
    for f in en_all:
        k = (f["Planta"], f["Fecha_Hora"])
        if k in avisadas:
            f["Alertado"] = avisadas[k]
    en_all.sort(key=lambda f: (f["Planta"], f["Fecha_Hora"]))
    escribir(s / "energia_exportada.csv", en_all, energia_exportada.COLUMNAS)
    res["energia_exportada.csv"] = {"viejo": len(ev), "nuevo": len(en), "resultado": len(en_all)}
    est_v, est_n = leer_json(v / "energia_exportada_estado.json"), leer_json(n / "energia_exportada_estado.json")
    est = {**est_v, **est_n}
    est["relleno_hecho"] = sorted(set(est_v.get("relleno_hecho", [])) | set(est_n.get("relleno_hecho", [])))
    escribir_json(s / "energia_exportada_estado.json", est)

    # ---- alarmas históricas: la copia nueva no tiene archivo; si lo tuviera, se combina por la clave oficial
    av, an = leer(v / "alarmas_historicas.csv"), leer(n / "alarmas_historicas.csv")
    ah_todas, _ = ah.combinar(av, an, datetime.now())
    with open(s / "alarmas_historicas.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=ah.COLUMNAS_CSV)
        w.writeheader()
        w.writerows(ah_todas)
    res["alarmas_historicas.csv"] = {"viejo": len(av), "nuevo": len(an), "resultado": len(ah_todas)}
    if (v / "alarmas_historicas.csv.bak").exists():
        shutil.copyfile(v / "alarmas_historicas.csv.bak", s / "alarmas_historicas.csv.bak")
    if (v / "alarmas_historicas_estado.json").exists():
        shutil.copyfile(v / "alarmas_historicas_estado.json", s / "alarmas_historicas_estado.json")

    # ---- alertas_estado.json: por inversor, el último aviso más reciente; «en_alerta» el de la copia nueva
    av_, an_ = leer_json(v / "alertas_estado.json"), leer_json(n / "alertas_estado.json")
    al: dict = {}
    for k in sorted(set(av_) | set(an_)):
        a1, a2 = av_.get(k, {}), an_.get(k, {})
        f = {**a1, **a2}
        envios = [x for x in (a1.get("ultimo_envio"), a2.get("ultimo_envio")) if x]
        if envios:
            f["ultimo_envio"] = max(envios)
        al[k] = f
    escribir_json(s / "alertas_estado.json", al)

    # ---- umbrales.json: historial de cambios de la copia vieja + lo leído más reciente
    uv, un = leer_json(v / "umbrales.json"), leer_json(n / "umbrales.json")
    um = {**uv, **un}
    cambios = {(c.get("id"), c.get("fecha")): c for c in (uv.get("cambios") or []) + (un.get("cambios") or [])}
    um["cambios"] = sorted(cambios.values(), key=lambda c: (c.get("fecha") or "", c.get("id") or ""))
    um["umbrales"] = {**(uv.get("umbrales") or {}), **(un.get("umbrales") or {})}
    escribir_json(s / "umbrales.json", um)

    # ---- potencia_nominal.json: la lectura más reciente
    shutil.copyfile(n / "potencia_nominal.json" if (n / "potencia_nominal.json").exists() else v / "potencia_nominal.json",
                    s / "potencia_nominal.json")

    # ---- Excel: del viejo, más las lecturas posteriores al borrado, más las hojas derivadas desde los CSV ya fusionados
    shutil.copyfile(v / "Indicadores_FusionSolar.xlsx", s / "Indicadores_FusionSolar.xlsx")
    cfg = load_config()
    ultimo_viejo = max(f["Fecha_Hora"] for f in hv)
    posteriores = [f for f in h if f["Fecha_Hora"] > ultimo_viejo]
    ids_bess = [e["id"] for e in (cfg.get("bess") or {}).get("equipos", [])]
    dcfg = cfg.get("disponibilidad") or {}
    excel_disp = {"filas": di, "desde": dcfg.get("excel_desde"), "ref": dcfg.get("horas_referencia", disponibilidad.HORAS_REF),
                  "pnom": {i["id"]: i.get("potencia_activa_max_kw") for i in cfg["inversores"]}}
    excel_energia = {"plantas": energia_exportada.plantas(cfg), "filas": energia_exportada.por_planta(en_all)}
    ruta = excel_indicadores.escribir(posteriores, cfg["inversores"], historico_completo=lambda: h, filas_bess=b, disp=excel_disp,
                                      bcd={"filas": cd, "ids": ids_bess}, alarmas=ah.por_planta(ah_todas), energia=excel_energia)
    res["excel"] = {"ruta": str(ruta), "lecturas_agregadas": len(posteriores)}
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
