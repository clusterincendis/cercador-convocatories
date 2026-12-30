# Cercador de convocatòries del CLÚSIC

Eina perquè els associats del Clúster de Seguretat Contra Incendis de Catalunya (CLÚSIC) trobin licitacions, subvencions i projectes del sector en un sol lloc.

- **Cercador (prova pilot):** https://clusterincendis.github.io/cercador-convocatories/
- **Dades:** `docs/data.json`, actualitzades automàticament de dilluns a divendres.

## Com funciona

1. Cada matí feiner, GitHub executa `collector/collect.py` (pestanya **Actions** › «Recollida diària de convocatòries»).
2. El programa consulta les fonts oficials:
   - **PSCP** (Generalitat de Catalunya, dades obertes): licitacions de tots els òrgans de contractació de Catalunya.
   - **CIDO** (Diputació de Barcelona): font complementària. Si no respon, només s'envia un avís per correu quan fa tres dies laborables seguits que falla (i es repeteix cada cinc).
   - **TED** (Unió Europea): licitacions d'Espanya, Andorra, França i Portugal.
   - **PLACSP** (Plataforma de Contratación del Sector Público): licitacions de l'Estat, les comunitats autònomes i els ens locals de fora de Catalunya. Es llegeix amb `collector/placsp.py`. El servidor és lent (uns 130 KB/s): cada dia només es baixen les novetats, fins a 15 minuts, i el que no hi cap es continua l'endemà. Avisa per correu amb el mateix criteri que el CIDO.
   - **BDNS** (Base de Dades Nacional de Subvencions).
3. Es queda només amb les convocatòries del sector i les classifica per temàtica, destinatari i àmbit. Compta **què es contracta, no qui ho contracta**: una compra d'un parc de bombers només hi entra si és de material contra incendis. Els incendis forestals no hi entren, tret dels plans de prevenció, d'autoprotecció o d'emergència. Cada fitxa indica per què hi surt. El criteri és a `collector/criteri.py`; les paraules i els codis CPV, a `collector/config.json`.
   - **Entitats d'inspecció i control (OCA, ECI, EAC):** també hi entren els contractes d'inspecció reglamentària, però només de l'Estat i si l'anunci esmenta instal·lacions contra incendis. A la PSCP, si el títol no ho diu, es consulta el fitxer oficial de l'anunci. Criteris: `inspeccio_control` a `collector/config.json`.
   - **Serveis coberts:** les 18 especialitats del cercador d'empreses associades del CLÚSIC. També hi entren les licitacions que tenen un lot o una part de contra incendis, encara que el títol no ho digui.
4. Desa el resultat a `docs/data.json`. La pàgina `docs/index.html` el llegeix i mostra el cercador amb filtres.

No hi ha cap servidor ni cap base de dades: tot funciona amb els serveis gratuïts de GitHub.

Si alguna font no respon al matí, una segona recollida (cap al migdia) torna a consultar només les que han fallat. Si continuen sense respondre, GitHub envia un correu «Run failed». Mentrestant es conserven les dades anteriors i la pàgina mostra un avís.

## Tasques habituals

- **Afegir o treure paraules clau, codis CPV o temàtiques:** edita `collector/config.json` directament a GitHub (icona del llapis) i desa. S'aplica a la recollida següent.
- **Executar la recollida a mà:** pestanya **Actions** › «Recollida diària de convocatòries» › **Run workflow**.
- **Veure si alguna font ha fallat:** la taula «D'on surten les dades», al peu del cercador, mostra quantes convocatòries ha aportat cada font. El detall tècnic és a `docs/diagnostic.json`.

## Integració a clusterincendis.com

El cercador es pot posar en un mòdul de codi de Divi que llegeixi `https://clusterincendis.github.io/cercador-convocatories/data.json`. La web no fa cap petició al WordPress per mostrar les dades.

## Avís

La classificació és automàtica i orientativa. Les condicions vàlides de cada convocatòria són les de l'anunci oficial i els plecs.
