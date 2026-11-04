"""Non-régression OPR Chantier 3.2 (vrai Edge, formats iPhone et PC, serveur de synchro simulé) :
fonctions existantes de la V3 + reprise d'anciennes données (V2 et V3) par la synchro + une page et des photos par visite."""
import tempfile, base64, functools, http.server, json, os, socketserver, sys, threading, hashlib, re
from playwright.sync_api import sync_playwright

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(tempfile.gettempdir(), "opr-chantier-captures"); os.makedirs(OUT, exist_ok=True)
class Silencieux(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
socketserver.ThreadingTCPServer.allow_reuse_address = True
srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Silencieux, directory=REPO)); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}/index.html"

ok, ko, console = [], [], []
# « tout est parti » : enAttente() seul passe à 0 un instant avant l'envoi (pendant l'écriture du chantier sur l'appareil)
ENVOYE = "()=>!saveT && !syncP && enAttente()===0 && (!ch || (sync.docs[ch.id]||{}).upd===ch.updated)"
def verif(c, m): (ok if c else ko).append(m); print(("OK     " if c else "ÉCHEC  ") + m, flush=True)

# --- serveur de synchro simulé (mêmes règles que serveur/synchro.sql) ---
ESP, SEQ, ENVOIS = {}, [0], []
def appel(fn, a):
    cle = a.get("p_cle", ""); h = hashlib.sha256(cle.encode()).hexdigest()
    if fn == "opr_ouvrir":
        if h in ESP: return {"ok": True}
        if not a.get("p_creer"): return {"ok": False, "erreur": "inconnu"}
        ESP[h] = {"docs": {}, "images": {}, "expirees": set()}; return {"ok": True, "cree": True}
    e = ESP.get(h)
    if e is None: return {"ok": False, "erreur": "inconnu"}
    if fn == "opr_tirer": return {"ok": True, "docs": sorted(({"id": k, **v} for k, v in e["docs"].items() if v["rev"] > (a.get("p_depuis") or 0)), key=lambda x: x["rev"])}
    if fn == "opr_pousser":
        i = a["p_id"]
        if i in e["docs"] and e["docs"][i]["rev"] != (a.get("p_base") or 0): return {"ok": False, "conflit": True, "rev": e["docs"][i]["rev"]}
        SEQ[0] += 1; e["docs"][i] = {"rev": SEQ[0], "data": None if a.get("p_supprime") else a["p_data"], "supprime": bool(a.get("p_supprime"))}; return {"ok": True, "rev": SEQ[0]}
    if fn == "opr_images_manquantes": return {"ok": True, "manquantes": [x for x in a["p_h"] if x not in e["images"] and x not in e["expirees"]]}
    if fn == "opr_image_poser":
        ENVOIS.append(a["p_h"]); e["images"].setdefault(a["p_h"], {"data": a["p_data"], "plan": bool(a.get("p_plan"))}); return {"ok": True}
    if fn == "opr_images_lire": return {"ok": True, "images": {x: e["images"][x]["data"] for x in a["p_h"][:10] if x in e["images"]}}
    if fn == "opr_etat": return {"ok": True, "chantiers": 0, "photos": 0, "plans": 0, "octets": 0, "quota": 1, "base": 1}
    return {"ok": True}
def vieillir_60_jours():
    """Ce que fait opr_tirer au bout de 60 jours : photos effacées (et notées), plans gardés."""
    for e in ESP.values():
        for x in [k for k, v in e["images"].items() if not v["plan"]]: del e["images"][x]; e["expirees"].add(x)
def simu(ctx):
    ctx.route("**/rest/v1/rpc/*", lambda route, req: route.fulfill(status=200, content_type="application/json",
        headers={"access-control-allow-origin": "*"}, body=json.dumps(appel(req.url.rsplit("/", 1)[1], json.loads(req.post_data or "{}")))))

def page(nav, p, nom, mobile):
    ctx = nav.new_context(**(p.devices["iPhone 13"] if mobile else {"viewport": {"width": 1366, "height": 860}}), service_workers="block", accept_downloads=True)
    simu(ctx); ctx.add_init_script("window.print=()=>{ window.__imprime=(window.__imprime||0)+1; };")
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.accept(d.default_value) if d.type == "prompt" else d.accept())
    pg.on("console", lambda m: m.type == "error" and console.append(f"{nom}: {m.text}"))
    pg.on("pageerror", lambda e: console.append(f"{nom} (exception): {e}"))
    return ctx, pg

def jpeg(pg, c, t, w=900, h=600):
    b = pg.evaluate("""([c,t,w,h])=>{const v=document.createElement('canvas');v.width=w;v.height=h;const x=v.getContext('2d');x.fillStyle=c;x.fillRect(0,0,w,h);
      x.fillStyle='#fff';x.font='bold 60px sans-serif';x.fillText(t,30,120);return v.toDataURL('image/jpeg',0.9).split(',')[1];}""", [c, t, w, h])
    return {"name": "img.jpg", "mimeType": "image/jpeg", "buffer": base64.b64decode(b)}

with sync_playwright() as p:
    nav = p.chromium.launch(channel="msedge", headless=True)
    for mobile in (True, False):
        F = "iPhone" if mobile else "PC"
        ctx, pg = page(nav, p, F, mobile)
        pg.goto(URL); pg.wait_for_selector("#syncLine")
        # 1) reprise d'une ancienne V2 (clé « state ») + d'un chantier V3 sans les champs de synchro
        img = "data:image/jpeg;base64," + base64.b64encode(jpeg(pg, "#933", "V2")["buffer"]).decode()
        pg.evaluate("""async (img)=>{
          await IDB.set('state',{chantier:{nom:'Ancienne OPR V2',adresse:'1 rue V2'},seq:1,plans:[],reserves:[{id:'r1',num:1,desc:'Réserve V2',photos:[img],gravite:'majeure',statut:'lever'}]});
          await IDB.del('idx');
          await IDB.set('ch:cV3ancien',{id:'cV3ancien',v:3,nom:'Chantier V3 existant',adresse:'3 rue V3',created:'2026-10-20',updated:1761500000000,lastModule:'suivi',plans:[],
            opr:{date:'',presents:'',obs:'',seq:0,reserves:[]},suivi:{seq:1,vseq:1,cur:'v1',visites:[{id:'v1',num:1,date:'2026-10-20'}],points:[{id:'p1',num:1,desc:'Point V3',photos:[img],type:'afaire',prio:'normale',statut:'ouvert',visiteId:'v1'}]}});
        }""", img)
        pg.reload(); pg.wait_for_selector("#syncLine")
        noms = pg.evaluate("()=>idx.chantiers.map(c=>c.nom)")
        verif("Ancienne OPR V2" in noms, f"{F} : reprise des données V2")
        pg.evaluate("async()=>{ const c=await IDB.get('ch:cV3ancien'); idx.chantiers.push(summary(cleanChantier(c))); await saveIdx(); renderHome(); }")
        pv = pg.evaluate("async()=>{ const a=cleanChantier(await IDB.get('ch:cV3ancien')).suivi.points[0].pm, b=cleanChantier(await IDB.get('ch:cV3ancien')).suivi.points[0].pm; return [a.map(m=>m.v), a[0].i===b[0].i]; }")
        verif(pv == [["v1"], True], f"{F} : photo d'avant la V3.2 rangée dans la visite où le point a été relevé, identifiant stable")

        # 2) saisie courante : le suivi s'ouvre sur la liste des visites
        pg.click("#hNew"); pg.fill("#cNom", "Chantier régression"); pg.fill("#cEntreprises", "Plâtrerie — Ent. X\nÉlectricité — Ent. Y"); pg.click("#cSave")
        pg.wait_for_selector("#vCh:not([hidden])")
        verif(pg.text_content("#fab").strip() == "＋ Nouvelle visite", f"{F} : chantier neuf = liste des visites")
        pg.click("#fab"); pg.wait_for_selector("#shVisite.on"); pg.click("#vSave"); pg.wait_for_timeout(350)
        pg.click("#fab"); pg.wait_for_selector("#shItem.on"); pg.fill("#iDesc", "Joint à reprendre"); pg.fill("#iLot", "Plâtrerie — Ent. X")
        pg.click("#iType button[data-v='qualite']"); pg.click("#iPrio button[data-v='urgente']")
        pg.set_input_files("#iFileGal", jpeg(pg, "#355", "P1")); pg.wait_for_selector("#iPhotos .photo img"); pg.click("#iSave"); pg.wait_for_timeout(350)
        pg.click("#fab"); pg.fill("#iDesc", "Gaine électrique"); pg.click("#iStatutP button[data-v='fait']"); pg.click("#iSave"); pg.wait_for_timeout(350)
        e = pg.evaluate("()=>({n:ch.suivi.points.length, v:ch.suivi.visites.length, t:ch.suivi.points[0].type, f:ch.suivi.points[1].statut, d:ch.suivi.points[1].dateFait})")
        verif(e["n"] == 2 and e["v"] == 1 and e["t"] == "qualite" and e["f"] == "fait" and e["d"], f"{F} : points, visite auto, statut soldé")
        pg.click("#ctxBack"); pg.click("#fab"); pg.wait_for_selector("#shVisite.on"); pg.fill("#vAvancement", "Cloisons terminées"); pg.click("#vSave"); pg.wait_for_timeout(350)
        verif(pg.evaluate("()=>ch.suivi.visites.length") == 2, f"{F} : nouvelle visite")
        # une page par visite : la visite n°2 a ses propres photos
        v1, v2 = pg.evaluate("()=>[...ch.suivi.visites].sort((a,b)=>a.num-b.num).map(v=>v.id)")
        pid = pg.evaluate("()=>ch.suivi.points[0].id")
        verif(pg.locator(f"#liste .carte[data-id='{pid}']").count() == 1 and "Encore ouverts" in pg.text_content("#liste"),
              f"{F} : page de la visite n°2 : le point ouvert de la visite n°1 y est suivi")
        pg.click(f"#liste .carte[data-id='{pid}']"); pg.wait_for_selector("#shItem.on")
        verif(pg.locator("#iPhotos .phgrp").count() == 2, f"{F} : fiche du point : photos rangées par visite")
        pg.set_input_files("#iFileGal", jpeg(pg, "#538", "P1-V2")); pg.wait_for_function("()=>document.querySelectorAll('#iPhotos .photo img').length===2")
        pg.click("#iSave"); pg.wait_for_timeout(350)
        verif(pg.evaluate("()=>ch.suivi.points[0].pm.map(m=>m.v)") == [v1, v2], f"{F} : photo prise à la visite n°2 rattachée à la visite n°2")
        pg.set_input_files("#vFileGal", jpeg(pg, "#835", "VUE V2")); pg.wait_for_function("()=>curVisite().photos.length===1")
        verif(pg.locator("#liste .photos .photo img").count() == 1, f"{F} : photo générale de la visite n°2")
        pg.screenshot(path=os.path.join(OUT, f"reg-{F}-visite-2.png"))
        pg.click("#btnExport"); pg.wait_for_timeout(1200)
        cr = pg.evaluate("()=>({n:document.querySelectorAll('#pv img.pvphoto').length, g:document.querySelectorAll('#pv img.pvphoto.grand').length})")
        verif(cr == {"n": 2, "g": 1}, f"{F} : CR de la visite n°2 : ses photos seulement ({cr})")
        pg.click("#ctxBack"); pg.wait_for_selector("#liste .vcard")
        verif(pg.locator("#liste .vcard").count() == 2 and "dernière" in pg.text_content(f"#liste .vcard[data-id='{v2}']"), f"{F} : liste des visites")
        pg.screenshot(path=os.path.join(OUT, f"reg-{F}-visites.png"))
        pg.click(f"#liste .vcard[data-id='{v1}']"); pg.wait_for_timeout(300)
        verif(pg.locator("#liste .photos .photo").count() == 0 and pg.locator("#liste .carte").count() == 2, f"{F} : page de la visite n°1 : ses 2 points, aucune photo de la n°2")
        pg.click("#btnExport"); pg.wait_for_timeout(1200)
        cr = pg.evaluate("()=>({n:document.querySelectorAll('#pv img.pvphoto').length, g:document.querySelectorAll('#pv img.pvphoto.grand').length})")
        verif(cr == {"n": 1, "g": 0}, f"{F} : CR de la visite n°1 : ses photos seulement ({cr})")
        # point déjà soldé à la visite n°1, photographié à la visite n°2 : il figure au CR de la visite n°2
        pg.click("#ctxBack"); pg.click("#lienTous"); pg.click("#filtres .chip[data-f='tous']")
        pid2 = pg.evaluate("()=>ch.suivi.points[1].id"); pg.click(f"#liste .carte[data-id='{pid2}']"); pg.wait_for_selector("#shItem.on")
        pg.set_input_files("#iFileGal", jpeg(pg, "#385", "P2-V2")); pg.wait_for_selector("#iPhotos .photo img"); pg.click("#iSave"); pg.wait_for_timeout(350)
        pg.click("#ctxBack"); pg.click(f"#liste .vcard[data-id='{v2}']"); pg.wait_for_timeout(300)
        pg.click("#btnExport"); pg.wait_for_timeout(1200)
        cr = pg.evaluate("()=>({n:document.querySelectorAll('#pv img.pvphoto').length, a:document.querySelector('#pv').textContent.includes('Autres points suivis')})")
        verif(pg.evaluate("()=>ch.suivi.points[1].pm.map(m=>m.v)") == [v2] and cr == {"n": 3, "a": True},
              f"{F} : point déjà soldé photographié à la visite n°2 : dans son CR ({cr})")
        # report en réserve (la réserve reprend toutes les photos du point)
        pg.click(f"#liste .carte[data-id='{pid}']"); pg.wait_for_selector("#shItem.on")
        pg.click("#iToRes"); pg.wait_for_timeout(500); pg.click("#iSave"); pg.wait_for_timeout(350)
        r = pg.evaluate("()=>({m:ui.module, n:ch.opr.reserves.length, g:ch.opr.reserves[0]&&ch.opr.reserves[0].gravite, ph:ch.opr.reserves[0]&&ch.opr.reserves[0].photos.length})")
        verif(r["m"] == "opr" and r["n"] == 1 and r["g"] == "majeure" and r["ph"] == 2, f"{F} : report d'un point en réserve OPR")
        # plan + pointage
        pg.set_input_files("#planFile", jpeg(pg, "#246", "PLAN", 1400, 1000)); pg.wait_for_selector("#planStage:not([hidden])"); pg.wait_for_timeout(400)
        pg.click("#planPlace"); bb = pg.locator("#planImg").bounding_box()
        pg.mouse.click(bb["x"] + bb["width"] * 0.4, bb["y"] + bb["height"] * 0.5); pg.wait_for_selector("#shItem.on")
        pg.fill("#iDesc", "Réserve pointée"); pg.click("#iSave"); pg.wait_for_timeout(400)
        verif(pg.locator("#planCanvas .pin").count() >= 1, f"{F} : pointage d'une réserve sur le plan")
        pg.screenshot(path=os.path.join(OUT, f"reg-{F}-plan.png"))
        # exports
        pg.click("#tabListe"); pg.click("#btnExport"); pg.wait_for_timeout(1200)
        verif(pg.evaluate("()=>window.__imprime||0") >= 1 and "Procès-verbal" in (pg.evaluate("()=>document.querySelector('#pv').textContent") or ""), f"{F} : PV d'OPR généré")
        with pg.expect_download() as dl:
            pg.click("#btnMenu"); pg.click("#menuBody .menu-item:has-text('Exporter en tableau')")
        verif(dl.value.suggested_filename.endswith(".csv"), f"{F} : export Excel (CSV)")
        if not mobile:
            with pg.expect_download() as dl:
                pg.click("#btnMenu"); pg.click("#menuBody .menu-item:has-text('Envoyer ce chantier')")
            chemin = dl.value.path(); data = json.load(open(chemin, encoding="utf-8"))
            verif(data["type"] == "opr-chantier" and len(data["chantier"]["suivi"]["points"]) == 2, f"{F} : export du chantier en fichier")
            pg.click("#btnBack"); pg.wait_for_timeout(300)
            pg.set_input_files("#importFile", chemin); pg.wait_for_timeout(1200)
            imp = pg.evaluate("()=>idx.chantiers.filter(c=>c.nom==='Chantier régression').map(c=>c.nbPoints+'|'+c.nbRes)")
            verif(imp == ["2|2"], f"{F} : import du fichier (remplacement confirmé, contenu intact : {imp})")
        # 3) synchro des anciennes données vers un 2e appareil
        if pg.evaluate("()=>!!ch"): pg.click("#btnBack"); pg.wait_for_timeout(300)
        pg.click("#syncLine"); pg.wait_for_selector("#shSync.on"); pg.click("#syCreer"); pg.wait_for_selector(".sy-code")
        pg.wait_for_function("()=>sync && sync.dernier>0 && !syncP", timeout=60000)
        code = pg.text_content(".sy-code")
        ctx2, pg2 = page(nav, p, F + "-2", not mobile); pg2.goto(URL); pg2.wait_for_selector("#syncLine")
        pg2.click("#syncLine"); pg2.wait_for_selector("#shSync.on"); pg2.fill("#syCode", code); pg2.click("#syRejoindre")
        pg2.wait_for_function("()=>sync && sync.dernier>0 && !syncP", timeout=60000)
        a = sorted(pg.evaluate("()=>idx.chantiers.map(c=>c.nom+'|'+c.nbPoints+'|'+c.nbRes)"))
        b = sorted(pg2.evaluate("()=>idx.chantiers.map(c=>c.nom+'|'+c.nbPoints+'|'+c.nbRes)"))
        verif(a == b and len(a) >= 3, f"{F} : V2 reprise + V3 existant + nouveaux chantiers recopiés sur l'autre appareil ({len(b)})")
        ph = pg2.evaluate("async()=>{const c=await IDB.get('ch:cV3ancien'); return c && c.suivi.points[0].photos.length}")
        verif(ph == 1, f"{F} : la photo du chantier V3 existant arrive aussi")
        vp = pg2.evaluate("""async()=>{ const s=idx.chantiers.find(c=>c.nom==='Chantier régression'); const c=cleanChantier(await IDB.get('ch:'+s.id));
          const v=[...c.suivi.visites].sort((a,b)=>a.num-b.num); return {ph:v.map(x=>x.photos.filter(IMG).length), pv:c.suivi.points.find(p=>p.num===1).pm.map(m=>v.findIndex(x=>x.id===m.v)+1)}; }""")
        verif(vp == {"ph": [0, 1], "pv": [1, 2]}, f"{F} : photos de visite et rattachement des photos recopiés sur l'autre appareil ({vp})")
        futur = pg.evaluate("""async()=>appliquerDistant({id:'cFutur', rev:1e9, supprime:false,
          data:await chiffrerJson({f:'opr-sync', v:SYNC_V+1, c:{id:'cFutur', nom:'Format futur'}})})""")
        verif(futur == "attente" and pg.evaluate("()=>!idx.chantiers.some(c=>c.id==='cFutur')"),
              f"{F} : chantier d'une version plus récente de l'appli : mis en attente, rien d'écrasé")
        u = pg.evaluate("""()=>{
          const img=c=>'data:image/jpeg;base64,'+c.repeat(400), A=img('A'), B=img('B'), C=img('C');
          const lot=n=>Array.from({length:n},(_,k)=>img('Q'+String(k).padStart(2,'0')));
          const base=()=>cleanChantier({id:'cF', nom:'F', suivi:{vseq:2, visites:[{id:'v1',num:1,photos:[A],u:5},{id:'v2',num:2,u:5}],
            points:[{id:'p1',num:1,desc:'d',visiteId:'v1',photos:[A,B],u:5}]}});
          const r={};
          // a) visite : photo ajoutée d'un côté, météo changée plus tard de l'autre → les deux
          const L=base(), R=base(); L.suivi.visites[0].photos.push(C); L.suivi.visites[0].pm.push(nouvellePhoto('')); L.suivi.visites[0].u=10; L.updated=10;
          R.suivi.visites[0].meteo='Pluie'; R.suivi.visites[0].u=20; R.updated=20;
          const f1=fusion(L,R).suivi.visites[0]; r.a=[f1.meteo, f1.photos.length];
          // b) photo retirée d'un côté, texte changé PLUS TARD de l'autre (qui l'a encore) → elle ne revient pas
          const L2=base(), R2=base(), q=L2.suivi.points[0]; L2.del[q.pm[1].i]=30; q.photos=[A]; q.pm=[q.pm[0]]; q.u=30; L2.updated=30;
          R2.suivi.points[0].desc='autre'; R2.suivi.points[0].u=40; R2.updated=40;
          const f2=fusion(L2,R2).suivi.points[0]; r.b=[f2.desc, f2.photos.length];
          // c) la même image prise à la visite n°1 puis à la n°2 : deux photos, deux visites
          const L3=base(), R3=base(), q3=L3.suivi.points[0]; q3.photos.push(A); q3.pm.push(nouvellePhoto('v2')); q3.u=10; L3.updated=10;
          R3.suivi.points[0].desc='x'; R3.suivi.points[0].u=20; R3.updated=20;
          r.c=fusion(L3,R3).suivi.points[0].pm.map(m=>m.v);
          // d) photo retirée du point : sa copie dans la réserve OPR reste
          const mk=()=>{ const c=base(); c.opr.reserves=[cleanReserve({id:'r1',num:1,desc:'res',photos:[A],pm:[{i:'fRES',v:'',t:1}],u:5})]; return c; };
          const L4=mk(), R4=mk(), q4=L4.suivi.points[0]; L4.del[q4.pm[0].i]=30; q4.photos=[B]; q4.pm=[q4.pm[1]]; q4.u=30; L4.updated=30;
          R4.opr.reserves[0].desc='res2'; R4.opr.reserves[0].u=40; R4.updated=40;
          const f4=fusion(L4,R4); r.d=[f4.suivi.points[0].photos.length, f4.opr.reserves[0].photos.length];
          // e) 59 photos + une ajoutée de chaque côté : les 61 restent
          const mk5=()=>cleanChantier({id:'cF', suivi:{vseq:1, visites:[{id:'v1',num:1,u:5}], points:[{id:'p1',num:1,visiteId:'v1',photos:lot(59),u:5}]}});
          const L5=mk5(), R5=mk5();
          L5.suivi.points[0].photos.push(img('X')); L5.suivi.points[0].pm.push(nouvellePhoto('v1')); L5.suivi.points[0].u=10; L5.updated=10;
          R5.suivi.points[0].photos.push(img('Y')); R5.suivi.points[0].pm.push(nouvellePhoto('v1')); R5.suivi.points[0].u=20; R5.updated=20;
          r.e=fusion(L5,R5).suivi.points[0].photos.length;
          // f) chantier reçu d'une V3.1, tronqué à 30 photos, sans photos de visite ni fiche pm : rien n'est perdu
          const loc=cleanChantier({id:'cF', suivi:{vseq:2, visites:[{id:'v1',num:1,u:5},{id:'v2',num:2,photos:[C],u:5}], points:[{id:'p1',num:1,visiteId:'v1',photos:lot(40),u:5}]}});
          loc.suivi.points[0].pm[29].v='v2';
          const v31=cleanChantier({id:'cF', suivi:{visites:[{id:'v1',num:1},{id:'v2',num:2}], points:[{id:'p1',num:1,visiteId:'v1',photos:lot(30)}]}});
          const n6=garderChampsV2(v31,loc); r.f=[v31.suivi.points[0].photos.length, v31.suivi.points[0].pm[29].v, v31.suivi.visites[1].photos.length, n6>0];
          // g) même photo : image d'un côté, repère « sur l'autre appareil » de l'autre → l'image est gardée
          const L7=base(), R7=base(); R7.suivi.points[0].photos[1]='#'+'a'.repeat(32); R7.suivi.points[0].u=20; R7.updated=20;
          r.g=fusion(L7,R7).suivi.points[0].photos[1]===B;
          // h) B retire la photo A puis rajoute la même image à la visite n°2 ; A modifie le texte plus tard → la nouvelle reste
          const L8=base(), R8=base(), q8=R8.suivi.points[0], idA=q8.pm[0].i;
          R8.del[idA]=30; q8.photos=[B,A]; q8.pm=[q8.pm[1], nouvellePhoto('v2')]; q8.u=30; R8.updated=30;
          L8.suivi.points[0].desc='texte'; L8.suivi.points[0].u=40; L8.updated=40;
          const f8=fusion(L8,R8).suivi.points[0]; r.h=[f8.desc, f8.pm.map(m=>m.v), f8.pm.some(m=>m.i===idA)];
          // i) avant la V3.2, deux appareils avaient ajouté hors ligne deux images différentes au même rang → les deux restent
          const un=ph=>cleanChantier({id:'cF', suivi:{vseq:1, visites:[{id:'v1',num:1,u:5}], points:[{id:'p1',num:1,visiteId:'v1',photos:ph,u:5}]}});
          const L9=un([A]), R9=un([B]); L9.suivi.points[0].u=10; L9.updated=10; R9.suivi.points[0].u=20; R9.updated=20;
          r.i=fusion(L9,R9).suivi.points[0].photos.length;
          // j) photo d'avant la V3.2 retirée ici, encore dans un chantier reçu d'une V3.1 → elle ne revient pas, la trace reste
          const lj=un([A,B]), qj=lj.suivi.points[0], idAj=qj.pm[0].i; lj.del[idAj]=30; qj.photos=[B]; qj.pm=[qj.pm[1]];
          const rj=un([A,B]); const nj=garderChampsV2(rj,lj); r.j=[rj.suivi.points[0].photos.length, !!rj.del[idAj], nj>0];
          // k) chantier reçu d'une V3.1 identique à nos photos d'avant la V3.2 → rien à reprendre, rien à renvoyer
          r.k=garderChampsV2(un([A,B]),un([A,B]));
          return r;
        }""")
        verif(u == {"a": ["Pluie", 2], "b": ["autre", 1], "c": ["v1", "v1", "v2"], "d": [1, 1], "e": 61, "f": [40, "v2", 1, True], "g": True,
                    "h": ["texte", ["v1", "v2"], False], "i": 2, "j": [1, True, True], "k": 0},
              f"{F} : fusion des photos : rien de perdu, rien de ressuscité, copie en réserve indépendante, V3.1 sans perte ({u})")
        # pas de boucle : chantier ouvert, synchro au repos → au plus 1 appel serveur en 12 s
        pg.click("#syClose"); pg.click("#chList .ccard:has-text('Chantier V3 existant')"); pg.wait_for_selector("#vCh:not([hidden])")
        pg.evaluate("()=>synchroniser()"); appels = []
        pg.on("request", lambda r: "/rpc/" in r.url and appels.append(r.url.rsplit("/", 1)[1]))
        pg.wait_for_timeout(12000)
        verif(len(appels) <= 1, f"{F} : chantier ouvert, pas de synchro en boucle ({len(appels)} appel(s) en 12 s)")
        # une modif au PC/téléphone ouvert part toute seule (≈ 4 s) et arrive sur l'autre appareil
        pg.evaluate("()=>{ ch.suivi.points[0].desc='Modifié chantier ouvert'; persist(); }")
        pg.wait_for_function(ENVOYE, timeout=20000)
        pg2.evaluate("()=>synchroniser()")
        d2 = pg2.evaluate("async()=>(await IDB.get('ch:cV3ancien')).suivi.points[0].desc")
        verif(d2 == "Modifié chantier ouvert", f"{F} : modif envoyée seule depuis un chantier ouvert, reçue en face ({d2})")

        if not mobile:
            # 4) réception pendant une saisie : rien n'est appliqué tant que le formulaire est ouvert
            if pg2.locator("#shSync.on").count(): pg2.click("#syClose"); pg2.wait_for_timeout(300)
            pg2.click("#chList .ccard:has-text('Chantier V3 existant')"); pg2.wait_for_selector("#vCh:not([hidden])")
            pg2.click("#liste .vcard[data-id='v1']"); pg2.wait_for_timeout(200)
            pid = pg2.evaluate("()=>ch.suivi.points[0].id")
            pg2.click(f"#liste .carte[data-id='{pid}']"); pg2.wait_for_selector("#shItem.on")
            pg.evaluate("()=>{ ch.suivi.points[0].desc='Changé en face pendant la saisie'; persist(); }")
            pg.wait_for_function(ENVOYE, timeout=20000)
            pg2.evaluate("()=>synchroniser()")
            verif(pg2.evaluate("()=>ch.suivi.points[0].desc") == "Modifié chantier ouvert", "saisie en cours : la synchro est reportée")
            pg2.evaluate("async()=>{ await cycle(); }")   # cas Codex : une synchro déjà partie quand le formulaire s'ouvre
            r = pg2.evaluate("()=>({d:ch.suivi.points[0].desc, diff:[...differes]})")
            verif(r["d"] == "Modifié chantier ouvert" and r["diff"], "saisie en cours : une réception déjà partie attend la fermeture du formulaire")
            pg2.click("#iCancel"); pg2.wait_for_timeout(400); pg2.evaluate("()=>synchroniser()")
            verif(pg2.evaluate("()=>ch.suivi.points[0].desc") == "Changé en face pendant la saisie", "formulaire fermé : la réception s'applique")

            # 5) photos effacées du serveur après 60 jours : un nouvel appareil a un repère, rien n'est perdu
            pg.set_input_files("#planFile", jpeg(pg, "#264", "PLAN 60J", 1400, 1000)); pg.wait_for_timeout(800)
            pg.wait_for_function(ENVOYE, timeout=20000)
            vieillir_60_jours()
            ctx3, pg3 = page(nav, p, "PC-3", False); pg3.goto(URL); pg3.wait_for_selector("#syncLine")
            pg3.click("#syncLine"); pg3.wait_for_selector("#shSync.on"); pg3.fill("#syCode", code); pg3.click("#syRejoindre")
            pg3.wait_for_function("()=>sync && sync.dernier>0 && !syncP", timeout=60000)
            c3 = pg3.evaluate("async()=>{ const c=cleanChantier(await IDB.get('ch:cV3ancien')); return {ph:c.suivi.points[0].photos, plans:c.plans.map(p=>IMG(p.img))}; }")
            verif(len(c3["ph"]) == 1 and c3["ph"][0].startswith("#") and True in c3["plans"],
                  "après 60 jours : nouvel appareil = repère « sur l'autre appareil » pour la photo, plan bien reçu")
            pg3.click("#syClose"); pg3.click("#chList .ccard:has-text('Chantier V3 existant')"); pg3.wait_for_selector("#vCh:not([hidden])")
            pg3.click("#liste .vcard[data-id='v1']"); pg3.wait_for_timeout(200)
            pid = pg3.evaluate("()=>ch.suivi.points[0].id"); pg3.click(f"#liste .carte[data-id='{pid}']"); pg3.wait_for_selector("#shItem.on")
            verif(pg3.locator("#iPhotos .photo.absente").count() == 1, "après 60 jours : vignette « Sur l'autre appareil » dans le formulaire")
            pg3.screenshot(path=os.path.join(OUT, "reg-60-jours-repere.png"))
            pg3.fill("#iDesc", "Modifié sur le 3e appareil"); pg3.click("#iSave"); pg3.wait_for_timeout(400)
            pg3.wait_for_function(ENVOYE, timeout=20000)
            n_envois = len(ENVOIS)
            pg.evaluate("()=>synchroniser()")
            r = pg.evaluate("()=>({d:ch.suivi.points[0].desc, ph:ch.suivi.points[0].photos.map(x=>IMG(x))})")
            verif(r["d"] == "Modifié sur le 3e appareil" and r["ph"] == [True], "après 60 jours : l'appareil d'origine garde sa vraie photo")
            pg.evaluate("()=>{ ch.suivi.points[0].desc='Encore modifié'; persist(); }")
            pg.wait_for_function(ENVOYE, timeout=20000)
            verif(len(ENVOIS) == n_envois, "après 60 jours : une photo effacée n'est pas renvoyée au serveur")
            pg3.click("#iCancel") if pg3.locator("#shItem.on").count() else None
            pg3.click("#btnMenu"); pg3.click("#menuBody .menu-item:has-text('Compte rendu')"); pg3.wait_for_timeout(1200)
            verif(pg3.evaluate("()=>window.__imprime||0") >= 1, "après 60 jours : compte rendu PDF généré malgré la photo absente")
            ctx3.close()
        ctx2.close(); ctx.close()
    nav.close()
srv.shutdown()
print(f"\n{len(ok)} contrôles OK, {len(ko)} en échec")
for c in console: print("   console :", c)
sys.exit(1 if ko else 0)
