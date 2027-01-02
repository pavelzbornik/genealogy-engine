// Fixed interface copy. Family names, evidence and working instructions stay as recorded.
export const languages = { en: "English", cs: "Čeština", fr: "Français" };
const labels = new Map(
  `
mainFamilies|Main families|Hlavní rodiny|Familles principales
familyList|Families and surnames|Rodiny a příjmení|Familles et noms
familyQuery|Family, branch or surname|Rodina, větev nebo příjmení|Famille, branche ou nom
familyAz|Other surnames A–Z|Další příjmení A–Z|Autres noms A–Z
familyOthers|Other groups|Ostatní skupiny|Autres groupes
familyAll|Whole family|Celá rodina|Toute la famille
uncertainName|Uncertain surname|Nejisté příjmení|Nom incertain
familyPath|Path to the family ancestor|Cesta k předkovi rodiny|Chemin vers l’ancêtre
familyCitations|Cited links|Doložené vazby|Liens documentés
fatherSide|Father’s side|Otcova strana|Côté paternel
motherSide|Mother’s side|Matčina strana|Côté maternel
noAnchor|Family ancestor unresolved|Předek rodiny není určen|Ancêtre non identifié
noFamilyPath|No accepted path to the root|Bez přijaté vazby k výchozí osobě|Aucun lien établi avec la racine
familyCaution|Shared names and places alone do not establish kinship.|Stejné příjmení ani obec samy o sobě nepotvrzují příbuzenství.|Un même nom ou lieu ne suffit pas à établir un lien de parenté.
familyGuide|Choose a family to see its branches and the path to its ancestor.|Vyberte rodinu pro zobrazení větví a cesty k předkovi.|Choisissez une famille pour voir ses branches et son ascendance.
eventOk|Supported by a record|Doloženo|Acte à l’appui
eventPartial|Known without direct evidence|Údaj bez přímého dokladu|Information sans preuve directe
eventAbsent|Fact and record missing|Údaj i doklad chybí|Information et acte manquants
eventNa|Unknown or not expected|Neurčeno nebo se netýká|Indéterminé ou sans objet
eventCover|Event coverage|Pokrytí událostí|Couverture des événements
eventRate|People with direct evidence among those for whom the event applies. Each person counts once. For repeated events the least complete entry counts.|Podíl osob s přímým dokladem z těch, u nichž událost očekáváme. Každou osobu počítáme jednou podle nejméně doloženého výskytu.|Personnes avec preuve directe parmi les personnes concernées. Chacun compte une fois selon le cas le moins documenté.
eventJob|Occupation|Povolání|Profession
eventQuestions|Open questions about this person|Otevřené otázky k této osobě|Questions ouvertes sur cette personne
eventClose|Close|Zavřít|Fermer
eventRetry|Retry|Zkusit znovu|Réessayer
eventError|Evidence unavailable|Doklady nejsou dostupné|Sources indisponibles
lifeTab|Life and family|Život a rodina|Vie et famille
checksTab|Questions and checks|Otázky a kontroly|Questions et vérifications
researchTab|Research|Výzkum|Recherche
historyTitle|Research history|Historie výzkumu|Historique des recherches
historyEvent|Event and place|Událost a místo|Événement et lieu
historySource|Source and coverage|Zdroj a rozsah|Source et étendue
historyResult|Result and next step|Výsledek a další krok|Résultat et prochaine étape
historyDate|Logged|Zapsáno|Consigné le
historyLinked|Linked searches|Přiřazené rešerše|Recherches associées
historyPossible|Possible mentions|Možné zmínky|Mentions possibles
historyLimit|Identity unconfirmed|Totožnost není ověřena|Identité à confirmer
historyNegative|No entry in the range checked|V prohledaném rozsahu bez nálezu|Aucun acte dans la partie consultée
historyLimited|Incomplete search|Neúplná rešerše|Recherche incomplète
historyFound|Entry found|Záznam nalezen|Acte trouvé
historyElsewhere|Entry found elsewhere|Záznam nalezen jinde|Acte trouvé ailleurs
historyMixed|Mixed results|Různé výsledky|Résultats divers
historyUnknown|Outcome not recorded|Výsledek nebyl zapsán|Résultat non consigné
historyMissing|Coverage not recorded|Rozsah nebyl zapsán|Étendue non précisée
historyWarning|Check what was searched before ruling out a register.|Před vyloučením matriky ověřte rozsah hledání.|Vérifiez les pages consultées avant d’écarter un registre.
historyReview|Inspect search|Otevřít rešerši|Vérifier la recherche
historyMany|Note about several people|Poznámka k více osobám|Note sur plusieurs personnes
historyNote|Full note|Celá poznámka|Note complète
historyRegister|Register|Matrika|Registre
historyCatalog|Catalogue|Katalog|Catalogue
historyCompiled|Compiled research|Zpracované rešerše|Travaux antérieurs
historyBlocked|Access blocked|Přístup odepřen|Accès bloqué
historyPages|Pages|Strany|Pages
historyScan|Scan|Snímek|Vue
historyTree|In the tree|V rodokmenu|Dans l’arbre
historyEntry|In the source|V prameni|Dans la source
historyTech|Technical details|Technické údaje|Détails techniques
historyCompare|Compare dates|Porovnat údaje|Comparer les dates
profileNames|Names used|Další jména|Autres noms
profileGap|Look for a record naming both people and their relationship.|Vyhledejte doklad se jmény obou osob a jejich vztahem.|Cherchez un acte qui nomme les deux personnes et précise leur lien.
profileRule|Review conflicting or incomplete facts against the records.|Porovnejte rozporné nebo neúplné údaje s doklady.|Comparez les informations contradictoires ou incomplètes avec les actes.
recordFull|View full source|Celý pramen|Voir la source complète
recordPick|Choose a record|Vybrat záznam|Choisir un acte
recordText|Transcription|Přepis|Transcription
recordTranslation|Translation|Překlad|Traduction
recordSummary|Interpretation|Výklad|Interprétation
recordUncertain|Uncertain reading|Nejisté čtení|Lecture incertaine
recordNoText|No transcription available.|Přepis není k dispozici.|Transcription indisponible.
recordNoScan|No local image available.|Místní snímek není k dispozici.|Aucune image locale.
recordNoMark|No matching annotation.|Chybí odpovídající označení.|Aucune annotation correspondante.
recordReset|Reset zoom|Obnovit velikost|Réinitialiser le zoom
recordPassages|Marked passages|Označená místa|Passages annotés
recordUnavailable|This record is unavailable. Try again or choose another record.|Záznam není dostupný. Zkuste to znovu nebo vyberte jiný.|Acte indisponible. Réessayez ou choisissez un autre acte.
familyRootAnchor|This family starts at the root person. No intervening links.|Tato rodina začíná u výchozí osoby. Žádné mezilehlé vazby.|Cette famille commence à la personne de départ. Aucun lien intermédiaire.
familyRelation|Relationship to root|Vztah k výchozí osobě|Lien avec la personne de départ
recordRelationship|Relationship cited|Doložený vztah|Lien de parenté documenté
treeEarlier|Earlier generation|Předchozí generace|Génération précédente
treeLater|Later generation|Další generace|Génération suivante
treeNextHome|Next household|Další rodina|Foyer suivant
treeFit|Fit tree|Přizpůsobit strom|Ajuster l’arbre
treeIn|Zoom in|Přiblížit|Agrandir
treeOut|Zoom out|Oddálit|Réduire
treeLeft|Pan left|Posunout doleva|Déplacer à gauche
treeRight|Pan right|Posunout doprava|Déplacer à droite
treeUp|Pan up|Posunout nahoru|Déplacer vers le haut
treeDown|Pan down|Posunout dolů|Déplacer vers le bas
treeSelected|Selected person|Vybraná osoba|Personne sélectionnée
treeCited|Cited link|Doložená vazba|Lien documenté
treeUncited|Missing citation|Chybějící doklad|Source manquante
treeOutside|Outside this selection|Mimo tento výběr|Hors de cette sélection
treeChildren|Children|Děti|Enfants
treeParent|Only one parent is recorded for this household.|U této rodiny je zaznamenán jen jeden rodič.|Un seul parent est enregistré pour ce foyer.
treeRelative|Relatives|Příbuzní|Proches
treeEvidence|Evidence|Doklady|Sources
treeLead|These appearances are a lead. They do not establish kinship.|Společný výskyt je vodítko. Nedokládá příbuzenství.|Ces mentions donnent une piste. Elles ne prouvent pas la parenté.
treeProfile|Open private profile|Otevřít soukromý profil|Ouvrir la fiche privée
treeConnections|Family links in this view|Rodinné vazby v zobrazení|Liens familiaux affichés
treeEvents|Places and roles|Místa a role|Lieux et rôles
treeViewRecords|View records|Zobrazit záznamy|Voir les actes
treeCensus|Census|Sčítání lidu|Recensement
treeHead|Head of household|Hlava domácnosti|Chef de ménage
treeResident|Resident|Obyvatel|Résident
treePrincipal|Principal|Hlavní osoba|Personne concernée
treeBride|Bride|Nevěsta|Épouse
treeGroom|Groom|Ženich|Époux
treeAsWitness|Witness|Svědek|Témoin
treeAsGodparent|Godparent|Kmotr|Parrain ou marraine
treeDeath|Death|Úmrtí|Décès
treeBurial|Burial|Pohřeb|Sépulture
treeMissing|Missing details|Chybějící údaje|Informations manquantes
treeGap|Evidence gap|Chybí doklad|Lacune
treeParentField|Parent information|Údaje o rodičích|Informations sur les parents
treeSourceField|Sources|Doklady|Sources
treeText|People in this view|Osoby v tomto zobrazení|Personnes dans cette vue
tree|Family tree|Rodokmen|Arbre familial
treeGroups|Family groups|Rodinné skupiny|Groupes familiaux
treePlaces|Places|Místa|Lieux
treeIndex|Index|Rejstřík|Index
treeSurname|Surname|Příjmení|Nom de famille
treeBranch|Family branch|Rodinná větev|Branche familiale
treeArea|Area|Oblast|Région
treePlace|Town or parish|Obec nebo farnost|Commune ou paroisse
treeRole|Connection to place|Vztah k místu|Lien avec le lieu
treeAny|Any record|Všechny záznamy|Tous les actes
treeAllNames|All surnames|Všechna příjmení|Tous les noms
treeAllAreas|All areas|Všechny oblasti|Toutes les régions
treeAllPlaces|All places|Všechna místa|Tous les lieux
treeResidence|Residence|Bydliště|Résidence
treeMarriage|Marriage|Sňatek|Mariage
treeBaptism|Baptism|Křest|Baptême
treeBirth|Birth|Narození|Naissance
treeWitness|Witness only|Pouze svědek|Témoin uniquement
treeNoName|Unknown surname|Neznámé příjmení|Nom inconnu
treeNoArea|Unknown area|Neznámá oblast|Région inconnue
treeUnplaced|No known place|Bez známého místa|Sans lieu connu
treeUnmapped|Unmapped|Bez souřadnic|Sans coordonnées
oneTreePerson|person|osoba|personne
fewTreePerson|people|osoby|personnes
manyTreePerson|people|osob|personnes
oneTreeFamily|family|rodina|famille
fewTreeFamily|families|rodiny|familles
manyTreeFamily|families|rodin|familles
oneTreePlace|place|místo|lieu
fewTreePlace|places|místa|lieux
manyTreePlace|places|míst|lieux
oneTreeName|surname|příjmení|nom de famille
fewTreeName|surnames|příjmení|noms de famille
manyTreeName|surnames|příjmení|noms de famille
treeOverlap|Each person counts once. Someone can belong to several families as a child, parent or partner.|Každou osobu počítáme jednou. Jako dítě, rodič či partner může patřit do více rodin.|Chaque personne compte une fois. Elle peut figurer dans plusieurs familles comme enfant, parent ou partenaire.
treeShared|appears in both records.|se objevuje v obou záznamech.|figure dans les deux actes.
treeScroll|Scroll sideways for more places.|Další místa zobrazíte posunem do strany.|Faites défiler horizontalement pour voir les autres lieux.
treeGaps|People with evidence gaps|Osoby s chybějícími doklady|Personnes avec des lacunes
treeHelp|Each diagram previews up to four families. Earlier families start higher.|Náhled zobrazuje až čtyři rodiny. Starší rodiny jsou výše.|Chaque diagramme présente jusqu’à quatre familles. Les plus anciennes sont plus haut.
treeGeo|Choose a town or an area to see its families. A witness may have lived elsewhere.|Vyberte obec nebo oblast a zobrazte rodiny. Svědek mohl bydlet jinde.|Sélectionnez une commune ou une région pour voir les familles. Un témoin pouvait habiter ailleurs.
treeMap|Recorded coordinates|Zaznamenané souřadnice|Coordonnées enregistrées
treeClear|Clear all|Zrušit vše|Tout effacer
treeSearch|Name, year, place or ID|Jméno, rok, místo či ID|Nom, année, lieu ou identifiant
treeMore|Find more…|Najít další…|Chercher plus…
treeMoved|The selection changed after refresh. Showing the nearest available view.|Výběr se po aktualizaci změnil. Zobrazuje se nejbližší dostupný pohled.|La sélection a changé après actualisation. Voici la vue disponible la plus proche.
treeMatched|Matching people|Odpovídající osoby|Personnes sélectionnées
treeMembers|Family members|Členové rodiny|Membres de la famille
treeShow|Show in tree|Zobrazit ve stromu|Voir dans l’arbre
treeColumns|Places shown|Zobrazená místa|Lieux affichés
treeNoMap|No coordinates for these places. Choose from the list.|Místa nemají souřadnice. Vyberte ze seznamu.|Ces lieux sont sans coordonnées. Choisissez dans la liste.
worklist|Review in worklist|Projít seznam|Examiner la liste
possible|Possible connection|Možná příbuznost|Lien possible
witness|Shared witness|Společný svědek|Témoin commun
godparent|Shared godparent|Společný kmotr|Parrain ou marraine en commun
vyrizeno|Resolved|Vyřízeno|Traitée
fulfilled|Resolved|Vyřízeno|Traitée
zamitnuto|Refused|Zamítnuto|Refusée
rejected|Refused|Zamítnuto|Refusée
bez_odpovedi|No reply|Bez odpovědi|Sans réponse
no_reply|No reply|Bez odpovědi|Sans réponse
zruseno|Cancelled|Zrušeno|Annulée
cancelled|Cancelled|Zrušeno|Annulée
email|Email|E-mail|Courriel
post|Post|Pošta|Courrier
data_box|Data box|Datová schránka|Boîte de données
web_form|Web form|Webový formulář|Formulaire en ligne
in_person|In person|Osobně|Sur place
searchOrders|Search orders, providers or questions|Hledat zakázky, poskytovatele nebo otázky|Commandes, prestataires ou questions
allBranches|All branches|Všechny větve|Toutes les branches
openOrder|Open order|Otevřít zakázku|Ouvrir la commande
orderRef|Order|Zakázka|Commande
closeTask|Close details|Skrýt podrobnosti|Fermer les détails
trackerRecord|Tracker record|Záznam žádosti|Fiche de suivi
oneTask|task|úkol|tâche
fewTask|tasks|úkoly|tâches
manyTask|tasks|úkolů|tâches
oneQuestion|question|otázka|question
fewQuestion|questions|otázky|questions
manyQuestion|questions|otázek|questions
oneLink|link to|vazba k osobě|lien vers
fewLink|links to|vazby k osobě|liens vers
manyLink|links to|vazeb k osobě|liens vers
highCount|high priority|s vysokou prioritou|de priorité haute
citationGap|A family path exists, but at least one link lacks a supporting record.|Rodinná vazba existuje, ale nejméně jeden krok není doložen.|Un lien familial existe, mais il manque une source pour au moins une étape.
searchMail|Search people, requests or orders|Hledat osoby, žádosti nebo zakázky|Personnes, demandes ou commandes
orders|Research orders|Badatelské zakázky|Commandes de recherche
branchTasks|Tasks by branch|Úkoly podle větví|Tâches par branche
newOrder|New order|Nová zakázka|Nouvelle commande
planOrder|Plan an order|Naplánovat zakázku|Préparer une commande
saveOrder|Save order|Uložit zakázku|Enregistrer la commande
editOrder|Edit order|Upravit zakázku|Modifier la commande
archiveOrder|Archive order|Archivovat zakázku|Archiver la commande
restoreOrder|Restore order|Obnovit zakázku|Restaurer la commande
unlinkFirst|Unlink conversations before removing this order.|Před odstraněním odpojte konverzace.|Dissociez les conversations avant de supprimer la commande.
brief|Research brief|Zadání výzkumu|Objet de la recherche
provider|Provider|Poskytovatel|Prestataire
undecided|Provider undecided|Poskytovatel neurčen|Prestataire à définir
quote|Quote|Cenová nabídka|Devis
noQuote|No quote yet|Bez nabídky|Aucun devis
currency|Currency|Měna|Devise
noDate|No date set|Bez termínu|Sans échéance
stage|Stage|Fáze|Étape
active|Active|Aktivní|Actives
planned|Planned|Plánováno|Prévues
quoted|Quote received|Nabídka přijata|Devis reçu
inProgress|In progress|Probíhá|En cours
complete|Complete|Dokončeno|Terminées
archived|Archived|Archivováno|Archivées
linkedQuestions|Research questions|Badatelské otázky|Questions de recherche
threads|Conversations|Konverzace|Conversations
editPeople|Edit people|Upravit osoby|Modifier les personnes
savePeople|Save labels|Uložit štítky|Enregistrer les étiquettes
labels|Person labels|Štítky osob|Étiquettes de personnes
inherited|From questions|Z otázek|Liens issus des questions
linkOrder|Link order|Připojit zakázku|Associer une commande
changeOrder|Change order|Změnit zakázku|Changer de commande
linkMail|Link conversation|Připojit konverzaci|Associer une conversation
unlink|Unlink|Odpojit|Dissocier
link|Link|Připojit|Associer
moveHere|Move here|Přesunout sem|Déplacer ici
noThreads|No conversation yet.|Zatím žádná konverzace.|Aucune conversation.
noResult|No result recorded yet.|Zatím bez výsledku.|Aucun résultat enregistré.
noText|No message text recorded.|Text zprávy není uložen.|Texte du message absent.
replyNeeded|Reply needed|K vyřízení|Réponse à traiter
filed|Filed|Uzavřeno|Classées
requestWait|Waiting|Čeká se|En attente
waitsFor|Waiting for|Čeká na|Dépend de
senderYou|You|Vy|Vous
summary|Summary|Shrnutí|Résumé
odeslani|Sent|Odesláno|Envoyé
odpoved|Reply|Odpověď|Réponse
reply|Reply|Odpověď|Réponse
koncept|Draft|Koncept|Brouillon
draft|Draft|Koncept|Brouillon
konec_zadosti|Request closed|Žádost uzavřena|Demande close
request_closed|Request closed|Žádost uzavřena|Demande close
created|Created|Založeno|Créée
attempt|Attempt|Pokus|Tentative
closure|Closed|Uzavřeno|Clôture
draftOnly|Saving changes here never sends a request or accepts a quote.|Uložení neodešle žádost ani nepotvrdí nabídku.|Enregistrer ne transmet aucune demande et ne valide aucun devis.
orderConflict|Another edit was saved. Your draft is still here. Review changes before saving again.|Někdo uložil změnu. Před dalším uložením zkontrolujte svůj návrh.|Une modification a été enregistrée. Vérifiez votre brouillon avant de le soumettre à nouveau.
reviewChanges|Review latest version|Zkontrolovat změny|Vérifier la dernière version
saveFailed|Could not save. Check the fields and references.|Uložení selhalo. Zkontrolujte pole a odkazy.|Enregistrement impossible. Vérifiez les champs et les références.
branchRoot|Root person|Výchozí osoba|Personne de départ
collapseAll|Collapse all|Sbalit vše|Tout réduire
expandAll|Expand all|Rozbalit vše|Tout développer
sortGroup|Sort within branch|Řadit ve větvi|Tri dans la branche
closest|Closest first|Nejbližší první|Plus proches en premier
taskOverlap|A question can appear in several branches. The total counts it once.|Otázka se může objevit ve více větvích. Celkem se počítá jednou.|Une question peut figurer dans plusieurs branches. Le total la compte une fois.
directLine|Root and ancestors|Výchozí osoba a předci|Racine et ascendants
otherKin|Other relatives|Další příbuzní|Autres proches
noLink|Unlinked|Nepropojení|Sans lien
noRoot|No root configured|Výchozí osoba není nastavena|Racine non définie
missingPerson|Missing person|Chybějící osoba|Personne manquante
nameUnknown|Name unknown|Jméno neznámé|Nom inconnu
givenUnknown|Given name unknown|Křestní jméno neznámé|Prénom inconnu
neverNamed|Never named|Bez uděleného jména|Aucun prénom donné
stillborn|Stillborn|Mrtvě narozené dítě|Enfant mort-né
live_birth|Born alive|Živě narozené dítě|Enfant né vivant
listPosition|list position|pozice v seznamu|position dans la liste
noPath|No documented path|Bez doložené cesty|Aucun lien documenté
uncited|Missing citation|Chybí doklad|Source manquante
marriage|By marriage or partnership|Sňatkem nebo partnerstvím|Par alliance
rootPerson|Root person|Výchozí osoba|Personne de départ
ancestor|Ancestor|Předek|Ancêtre
grandmother|Grandmother|Babička|Grand-mère
grandfather|Grandfather|Dědeček|Grand-père
greatGrandmother|Great-grandmother|Prababička|Arrière-grand-mère
greatGrandfather|Great-grandfather|Pradědeček|Arrière-grand-père
greatUncle|Great-uncle|Prastrýc|Grand-oncle
greatAunt|Great-aunt|Prateta|Grand-tante
uncle|Uncle|Strýc|Oncle
aunt|Aunt|Teta|Tante
relative|Relative|Příbuzný|Proche
sibling|Sibling|Sourozenec|Frère ou sœur
couple|Partner|Partner|Partenaire
pathRecords|Records behind this path|Doklady pro tuto cestu|Sources du lien
connectionTo|Connection to|Vztah k osobě|Lien avec
more|More|Další|Plus
less|Less|Méně|Moins
steps|Next steps|Další kroky|Prochaines étapes
plan|No plan|Bez plánu|Sans plan
conflicts|Conflicts|Rozpory|Contradictions
withStep|questions have a next step|otázek má další krok|questions avec une prochaine étape
sentMail|archive requests sent|odeslaných žádostí|demandes envoyées
sentOne|archive request sent|odeslaná žádost|demande envoyée
sentFew|archive requests sent|odeslané žádosti|demandes envoyées
completeFields|All checked fields present|Všechny kontrolované údaje vyplněny|Tous les champs vérifiés sont renseignés
affected|people affected|dotčených osob|personnes concernées
manualReview|You decide which searches AI can take on.|O tom, co může prověřit AI, rozhodujete vy.|Vous décidez des recherches à confier à l’IA.
progress|Progress|Postup|Avancement
priority|Priority|Priorita|Priorité
yourPriority|Your priority|Vaše priorita|Votre priorité
ruleFindings|Rule findings|Nálezy pravidel|Résultats des contrôles
lastActivity|Last activity|Poslední aktivita|Dernière activité
personQuestions|Questions about this person|Otázky k této osobě|Questions sur cette personne
questionRecords|Question evidence|Podklady k otázce|Preuves liées à la question
savedDecision|Saved decision|Uložené rozhodnutí|Décision enregistrée
threadMoved|This conversation is no longer on this page.|Tato konverzace již na této stránce není.|Cette conversation ne figure plus sur cette page.
changedList|Saved. The question moved out of this list or page.|Uloženo. Otázka se již na této stránce nezobrazuje.|Enregistré. La question ne figure plus dans cette liste ou sur cette page.
unset|Unset|Neurčená|Non définie
high|High|Vysoká|Haute
normal|Normal|Běžná|Normale
low|Low|Nízká|Basse
due|Due|Termín|Échéance
branchCoverage|Branch coverage|Úplnost větví|Couverture des branches
noBranches|No branches recorded in this selection.|Ve výběru nejsou žádné větve.|Aucune branche dans cette sélection.
missingRules|Missing regional rules|Chybějící místní pravidla|Règles régionales absentes
manualSource|Source or office|Zdroj nebo úřad|Source ou service
access_reason|Access blocked|Přístup blokován|Accès bloqué
Unknown archive access|Unknown archive access|Přístup k archivu není znám|Accès aux archives inconnu
Unknown source|Unknown source|Neznámý zdroj|Source inconnue
Archive stopped or busy|Archive stopped or busy|Archiv je pozastavený nebo obsazený|Accès aux archives suspendu ou occupé
Archive requires a separate access decision|Archive requires a separate access decision|Přístup k archivu je třeba schválit zvlášť|L’accès aux archives nécessite une autorisation distincte
reviewDraft|Draft restored. Check the refreshed evidence before saving.|Návrh obnoven. Před uložením zkontrolujte podklady.|Brouillon restauré. Vérifiez les données avant d’enregistrer.
decision|Decision|Rozhodnutí|Décision
saveDecision|Save assessment|Uložit posouzení|Enregistrer l’évaluation
withdrawDecision|Withdraw assessment|Zrušit posouzení|Retirer l’évaluation
withdrawReason|Reason for withdrawal|Důvod zrušení|Motif du retrait
confirmWithdrawal|Confirm withdrawal|Potvrdit zrušení|Confirmer le retrait
cancel|Cancel|Zpět|Annuler
invalidDecision|Check the source, request status and required evidence.|Zkontrolujte zdroj, stav žádosti a požadované doklady.|Vérifiez la source, la demande et les preuves requises.
saved|Saved|Uloženo|Enregistré
savedStale|Saved. Refresh failed. Showing the previous snapshot.|Uloženo. Obnovení selhalo. Zobrazen předchozí snímek.|Enregistré. Échec de l’actualisation. Instantané précédent affiché.
changed|Evidence or queue changed. Keep your draft and refresh before saving again.|Podklady nebo fronta se změnily. Uložte si návrh a obnovte přehled.|Les données ou la file ont changé. Gardez votre brouillon et actualisez la vue.
separate|Saving leaves the queue order unchanged. Add eligible work separately.|Uložení nezmění pořadí ve frontě. Vhodné úkoly přidejte zvlášť.|L’enregistrement conserve l’ordre de la file. Ajoutez les tâches admissibles séparément.
related|Related people|Příbuzní|Proches
person|Private profile|Soukromý profil|Profil privé
family|View family page|Rodinná stránka|Voir la fiche familiale
noFamily|Family page unavailable|Rodinná stránka není dostupná|Fiche familiale indisponible
profileChecks|Profile checks|Kontroly profilu|Vérifications du profil
find|Name, ID or place|Jméno, ID nebo místo|Nom, identifiant ou lieu
moreFilters|Other filters|Další filtry|Autres filtres
father|Father|Otec|Père
mother|Mother|Matka|Mère
child|Child|Dítě|Enfant
spouse|Spouse|Partner|Conjoint
accepted|Accepted|Přijato|Accepté
disputed|Disputed|Sporné|Contesté
k_provereni|To investigate|K prověření|À vérifier
to_verify|To investigate|K prověření|À vérifier
probiha|In progress|Probíhá|En cours
in_progress|In progress|Probíhá|En cours
cekame|Waiting|Čekáme|En attente
uzavreno|Closed|Uzavřeno|Clos
reopenSession|Reopen workspace|Znovu otevřít|Rouvrir l’espace
expired|Session expired. Your last action was not retried.|Relace vypršela. Poslední akce se neopakovala.|Session expirée. La dernière action n’a pas été répétée.
staleDecision|Reassess this question|Posoudit znovu|Réévaluer cette question
noSource|Link a research source before assigning a search.|Nejprve propojte otázku se zdrojem.|Reliez une source avant d’attribuer une recherche.
key|Private workspace key|Klíč k pracovnímu prostoru|Clé de l’espace privé
login|Sign in|Přihlásit se|Se connecter
warning|Warning|Varování|Avertissement
actor|Contributor|Přispěvatel|Contributeur
date|Date|Datum|Date
name|Name|Jméno|Nom
status|Status|Stav|État
references|References|Odkazy|Références
candidates|Candidates|Kandidáti|Candidats
tasks|Tasks|Úkoly|Tâches
next_step|Next step|Další krok|Prochaine étape
role|Role|Role|Rôle
reopen|Reopen when|Znovu otevřít při|Rouvrir si
notes|Notes|Poznámky|Notes
channel|Channel|Způsob|Canal
confidence|Confidence|Jistota|Confiance
explanation_chain|Explanation|Odůvodnění|Explication
exception_reason|Exception reason|Důvod výjimky|Motif de l’exception
can|Questions AI can pursue|Otázky, které může řešit AI|Questions accessibles à l’IA
review|Check hard errors before extending the affected lines|Než budete pokračovat, prověřte chyby v těchto liniích|Vérifiez les erreurs avant de prolonger les lignées concernées
clean|No hard errors in this selection.|Ve výběru nejsou chyby.|Aucune erreur dans cette sélection.
scroll|Scroll sideways for more columns →|Další sloupce zobrazíte posunutím →|Faites défiler pour voir les autres colonnes →
choose|Choose a group|Vybrat skupinu|Choisir un groupe
shared|A finding or question can involve several groups. Unlinked means the surname connection is unproven.|Nález nebo otázka se může týkat více skupin. Nepropojená větev nemá prokázanou vazbu v rámci příjmení.|Un constat ou une question peut concerner plusieurs groupes. Le lien avec la lignée du même nom reste à prouver pour les branches non rattachées.
language|Language|Jazyk|Langue
refreshing|Refreshing…|Obnovuji…|Actualisation…
updated|Snapshot updated|Snímek obnoven|Instantané actualisé
noCases|No identity cases recorded in this selection.|Ve výběru nejsou případy totožnosti.|Aucun dossier d’identité pour cette sélection.
noQueue|Queue empty. Open an AI-ready question to add a task.|Fronta je prázdná. Úkol přidáte z otázky připravené pro AI.|File vide. Ouvrez une question accessible à l’IA pour ajouter une tâche.
noMail|No correspondence for this selection.|Ve výběru není korespondence.|Aucune correspondance pour cette sélection.
noActivity|No dated activity recorded.|Zatím žádná datovaná aktivita.|Aucune activité datée.
noSync|No project sync recorded|Synchronizace projektu nezaznamenána|Aucune synchronisation du projet consignée
files|Snapshot files|Soubory snímků|Fichiers locaux
invalid|Unreadable snapshot. Coverage unknown.|Nečitelný snímek. Pokrytí není známo.|Copie illisible. Couverture inconnue.
record_matches_read|Record matches|Shody záznamů|Correspondances d’actes
myheritage|MyHeritage|MyHeritage|MyHeritage
allMail|All mail|Veškerá pošta|Tout le courrier
queueLink|Project queue|Fronta projektu|File du projet
logLink|Activity log|Deník aktivit|Journal d’activité
private|Private research|Soukromý výzkum|Recherche privée
home|Overview|Přehled|Vue d’ensemble
overview|Research overview|Přehled výzkumu|État des recherches
branches|Branches|Větve|Branches
quality|Data quality|Kvalita dat|Qualité des données
ontology|Ontology|Ontologie|Ontologie
questions|Worklist|Seznam úkolů|Liste de travail
letters|Inbox|Doručená pošta|Boîte de réception
activity|Activity|Aktivita|Activité
researchers|Researchers|Badatelé|Chercheurs
queue|Agent queue|Fronta pro agenta|File de l’agent
fs|FamilySearch|FamilySearch|FamilySearch
cases|Identity cases|Případy totožnosti|Identités à vérifier
question|Question|Otázka|Question
refresh|Refresh|Obnovit|Actualiser
signout|Sign out|Odhlásit|Se déconnecter
back|Back|Zpět|Retour
scope|Scope|Výběr|Périmètre
whole|Whole database|Celá databáze|Toute la base
project|Entire project|Celý projekt|Projet entier
clear|Clear scope|Zrušit výběr|Effacer la sélection
label|Group|Skupina|Groupe
people|People|Osoby|Personnes
events|Events|Události|Événements
records|Records|Záznamy|Actes
unlinked|In unlinked branches|V nepropojených větvích|Branches non rattachées
openQuestions|Open questions|Otevřené otázky|Questions ouvertes
open|Open|Otevřené|Ouvertes
remaining|Remaining research|Zbývající výzkum|Recherches à poursuivre
ai|AI can continue|AI může pokračovat|L’IA peut poursuivre
manual|Needs your help|Potřebuje vaši pomoc|Votre aide est nécessaire
waiting|Waiting for a reply|Čeká na odpověď|En attente de réponse
unknown|Not assessed|Bez posouzení|À évaluer
exhausted|Known options exhausted|Známé možnosti vyčerpány|Pistes connues épuisées
closed|Closed|Uzavřené|Clôturées
answered|Answered|Vyřešené|Résolues
vycerpano|Closed, sources exhausted|Uzavřeno po vyčerpání zdrojů|Clôturées faute de sources
odlozeno|Postponed|Odložené|Reportées
deferred|Postponed|Odložené|Reportées
vyloucena|Ruled out|Vyloučené|Pistes écartées
ruled_out|Ruled out|Vyloučené|Pistes écartées
resolved|Resolved|Vyřešeno|Résolue
unassigned|No linked person|Bez přiřazené osoby|Sans personne liée
compare|Compare groups|Porovnat skupiny|Comparer les groupes
connection|Connection to tree|Vztah ke stromu|Lien avec l’arbre
lineage|Surname group|Skupina příjmení|Patronyme
branch|Branch|Větev|Branche
direct|Direct ancestors|Přímí předci|Ascendants directs
main|Other connected|Ostatní propojení|Autres personnes reliées
outside|Outside main tree|Mimo hlavní strom|Hors de l’arbre principal
unmatched|Unmatched|Bez skupiny|Hors groupe
line|Main line|Hlavní linie|Lignée principale
twig|Small offshoots|Malé větve|Petits rameaux
rest|Unplaced|Nezařazení|Non classés
overlap|Groups can overlap. Totals count each person and question once.|Skupiny se mohou překrývat. Součty počítají každou osobu a otázku jednou.|Les groupes peuvent se recouper. Chaque personne et question compte une seule fois dans le total.
legend|Select a percentage to inspect gaps. Flags count errors and warnings.|Procenta otevřou mezery. Příznaky počítají chyby a varování.|Sélectionnez un pourcentage pour voir les lacunes. Les alertes regroupent erreurs et avertissements.
flags|Flags|Příznaky|Alertes
ready|AI ready|Pro AI|Pour l’IA
birth_year|Birth year|Rok narození|Année de naissance
birth_place|Birthplace|Místo narození|Lieu de naissance
death_year|Death year|Rok úmrtí|Année de décès
death_place|Death place|Místo úmrtí|Lieu de décès
parents|Both parents|Oba rodiče|Deux parents
source|Has a source|Má zdroj|Avec source
coverage|Data completeness|Úplnost dat|Complétude des données
field|Field|Pole|Champ
filled|Filled|Vyplněno|Rempli
missing|Missing|Chybí|Manquant
gaps|Inspect gaps|Zobrazit mezery|Voir les lacunes
defYear|A recorded year in the life summary. Estimated search windows do not count.|Rok uvedený v přehledu života. Odhadovaná období se nepočítají.|Année inscrite dans le résumé de vie. Les intervalles de recherche estimés sont exclus.
defPlace|A resolved place, including places derived from another accepted event.|Určené místo včetně míst odvozených z jiné přijaté události.|Lieu identifié, y compris les lieux déduits d’un autre événement accepté.
defParents|An accepted link to both father and mother.|Přijatá vazba na otce i matku.|Liens acceptés vers le père et la mère.
defSource|Any linked record, including witnesses and mentions. This does not prove parentage.|Libovolný záznam včetně svědků a zmínek. Nedokládá rodičovství.|Tout acte lié, même comme témoin ou personne citée. La filiation reste à vérifier.
blanks|Blanks can be expected for witnesses or living people.|U svědků nebo žijících osob mohou údaje chybět.|Certaines lacunes sont normales pour les témoins ou les personnes en vie.
generations|Ancestor positions by generation|Pozice předků po generacích|Positions par génération
positions|Repeated ancestors occupy several positions.|Opakující se předci mají více pozic.|Un même ancêtre peut occuper plusieurs positions.
weak_links|Weak links|Slabé vazby|Liens fragiles
line_ends|Line ends|Konce linií|Fins de lignée
audit|Other checks|Další kontroly|Autres contrôles
results|Ontology results|Výsledky ontologie|Résultats de l’ontologie
rules|Inspect rules|Zobrazit pravidla|Voir les règles
full|Full database check|Kontrola celé databáze|Contrôle de toute la base
partial|Partial|Částečné|Partiel
failed|Check failed|Kontrola selhala|Échec du contrôle
hard|Hard errors|Chyby|Erreurs
soft|Warnings|Varování|Avertissements
info|Information|Informace|Informations
exceptions|Accepted exceptions|Přijaté výjimky|Exceptions acceptées
checkInfo|Findings in the selection. Accepted exceptions stay separate.|Nálezy ve výběru. Přijaté výjimky se počítají zvlášť.|Résultats de la sélection. Les exceptions acceptées sont comptées séparément.
latest|Latest activity|Poslední aktivita|Dernière activité
byActor|Grouped by the last recorded contributor.|Podle posledního známého přispěvatele.|Par dernier contributeur connu.
Unknown|Unknown|Neznámý|Inconnu
all|All|Vše|Tout
empty|No matching results|Žádné výsledky|Aucun résultat
noPeople|No matching people|Žádné osoby|Aucune personne
unavailable|Unavailable|Nedostupné|Indisponible
next|Next|Další|Suivant
previous|Previous|Předchozí|Précédent
search|Search|Hledat|Rechercher
details|Evidence and details|Doklady a podrobnosti|Preuves et détails
sources|Sources|Zdroje|Sources
logs|Searches|Pátrání|Recherches effectuées
history|History|Historie|Historique
assessment|Assessment|Posouzení|Évaluation
stalled|Review the search log before another attempt.|Před dalším pokusem zkontrolujte deník.|Consultez le journal avant une nouvelle tentative.
overdue|Overdue|Po lhůtě|En retard
send_now|Draft ready|Koncept připraven|Brouillon prêt
blocked|Blocked|Blokováno|Bloqué
sent|Sent|Odesláno|Envoyé
replied|Reply received|Odpověď přijata|Réponse reçue
unclear|Needs review|Ke kontrole|À vérifier
new_source|New source|Nový zdroj|Nouvelle source
excluded|Candidate excluded|Kandidát vyloučen|Candidat écarté
eligible|Deceased people|Zemřelé osoby|Personnes décédées
linked|Linked ID|Propojené ID|Identifiant lié
missingId|No linked ID|Bez ID|Sans identifiant
conflictId|Duplicate IDs|Duplicitní ID|Identifiants en double
read|All snapshot channels present|Všechny kanály ve snímku|Tous les canaux présents
unread|Incomplete snapshot|Neúplný snímek|Copie incomplète
last|Last recorded project sync|Poslední záznam synchronizace projektu|Dernière synchronisation consignée du projet
remote|Local evidence only. Current remote status is unknown.|Pouze místní doklady. Aktuální vzdálený stav není znám.|Données locales uniquement. L’état distant actuel est inconnu.
noFiles|No readable snapshot|Žádný čitelný snímek|Aucune copie lisible
snapshot|Snapshot|Snímek|Instantané
queued|Queued|Ve frontě|En attente
claimed|Picked up|Převzato|Pris en charge
claim|Pickup|Převzetí|Prise en charge
release|Return to queue|Vrátit do fronty|Remettre en file
result|Result|Výsledek|Résultat
correct|Correction|Oprava|Correction
assess|Assessment|Posouzení|Évaluation
withdraw|Withdrawal|Stažení|Retrait
instruction|Instructions and stopping point|Pokyny a podmínka ukončení|Consignes et critère d’arrêt
reason|Reason|Důvod|Motif
add|Add to next session|Přidat na příště|Ajouter à la prochaine séance
edit|Save changes|Uložit změny|Enregistrer
move|Move|Přesun|Déplacer
up|Move up|Posunout výš|Monter
down|Move down|Posunout níž|Descendre
remove|Remove|Odebrat|Retirer
undo|Undo|Vrátit změnu|Annuler
stale|Evidence changed. Refresh to reassess.|Podklady se změnily. Obnovte přehled.|Les données ont changé. Actualisez pour réévaluer.
conflict|The queue changed. Reload before editing.|Fronta se změnila. Před úpravou obnovte stránku.|La file a changé. Actualisez avant de modifier.
refreshFailed|Refresh failed. Showing the previous snapshot.|Obnovení selhalo. Zobrazen předchozí snímek.|Échec de l’actualisation. Instantané précédent affiché.
error|Could not complete the request.|Požadavek se nezdařil.|Échec de la demande.
auth|Check the key or sign in again.|Zkontrolujte klíč nebo se znovu přihlaste.|Vérifiez la clé ou reconnectez-vous.
`
    .trim()
    .split("\n")
    .map((line) => {
      const [key, ...text] = line.split("|");
      return [key, text];
    }),
);
export function label(key, lang) {
  return labels.get(key)?.[Object.keys(languages).indexOf(lang)] ?? key;
}
