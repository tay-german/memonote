# Fonti e limiti del motore di apprendimento

Questa nota documenta le decisioni della singola sessione. MemoNote non presenta
nessuna sequenza come universalmente «migliore» e non attribuisce percentuali di
efficacia ai preset. Calendario, notifiche, spaced repetition, SM-2 e FSRS sono
deliberatamente fuori da questa implementazione.

## Evidenze trasversali

- Il richiamo attivo favorisce l'apprendimento concettuale di materiali
  scientifici: Karpicke e Blunt, *Science* (2011),
  <https://pubmed.ncbi.nlm.nih.gov/21252317/>.
- La guida dell'Institute of Education Sciences raccomanda domande esplicative
  profonde, quizzing con richiamo e alternanza tra esempi svolti e problemi:
  <https://ies.ed.gov/ncee/wwc/PracticeGuide/1>.
- L'auto-spiegazione può superare la semplice ripetizione per fatti scientifici,
  ma non è un meccanismo universale indipendente dal compito e dal discente:
  <https://pubmed.ncbi.nlm.nih.gov/9769186/> e
  <https://pubmed.ncbi.nlm.nih.gov/42171417/>.

## Poesia e testo verbatim

La poesia richiede attenzione a forma, ordine, ritmo e recitazione. La
valutazione del programma Poetry Out Loud documenta la pratica di
memorizzazione e recitazione, non dimostra però che un'unica sequenza numerica
sia ottimale: <https://www.arts.gov/impact/research/publications/line-line-transforming-student-lives-and-learning-art-poetry>.

Per questo MemoNote implementa la composizione prudenziale
`whole → part → linking → cumulative → whole` con conteggi configurabili. Il
collegamento tra unità adiacenti evita di allenare versi isolati; non viene
mostrata alcuna percentuale di efficacia.

## Corano / Hifz

Studi osservativi descrivono il processo di Hifz come una pratica specifica e
multifase, non equivalente alla memorizzazione generica:
<https://nsuworks.nova.edu/tqr/vol26/iss7/8/>. La letteratura dedicata documenta
più metodi (tra cui ripetizione ayah-per-ayah e collegamento delle ayah), senza
stabilire un conteggio universale:
<https://ejournal.uin-suska.ac.id/index.php/alqudwah/article/view/30677> e
<https://jurnalalkhairat.org/ojs/index.php/fikrotuna/article/view/1183>.

I preset `3×3`, `5×5` e `10×10` sono quindi soltanto configurazioni. Non sono
numeri «magici» né prove di superiorità. Il motore usa ayah, rabt/collegamento e
recitazione cumulativa. Una ayah lunga viene segmentata solo quando l'utente
marca confini naturali con `||`; il software non presume di ricavarne
automaticamente sintassi o significato.

## Scientifico / concettuale

La sequenza presenta un concetto, nasconde il testo, chiede richiamo e
auto-spiegazione, collega concetti adiacenti e termina con un'applicazione. È
coerente con le evidenze sul retrieval e sulle domande esplicative citate sopra.
Non verifica automaticamente la correttezza della risposta: il player crea un
tempo di risposta e lascia all'utente il confronto con il testo.

## Matematica

Worked examples e alternanza con problemi hanno supporto moderato nella guida
IES. L'utilità degli esempi dipende però dalla presenza di spiegazioni e dal
livello di competenza; un esempio senza spiegazione non è automaticamente
superiore: <https://pubmed.ncbi.nlm.nih.gov/34458621/>.

MemoNote applica fading per passaggi: esempio svolto, previsione, pratica
guidata, aiuto ridotto, problema autonomo e, solo dopo l'acquisizione, problema
misto. Non inventa esercizi né soluzioni: i problemi e i passaggi devono essere
forniti dall'utente, separati in unità.

## Lingue straniere

La pratica ricettiva e quella produttiva trasferiscono solo parzialmente l'una
nell'altra; entrambe vanno esercitate:
<https://pubmed.ncbi.nlm.nih.gov/39222444/>. Gli interventi su pronuncia e
fluenza includono ascolto e ripetizione di frasi, ma l'esatta catena combinata
non è dimostrata come unica sequenza migliore:
<https://doi.org/10.1002/tesq.3027>.

Perciò il motore distingue input, comprensione, imitazione, richiamo, produzione
e transfer. La sintassi facoltativa di ogni riga è
`frase da imparare || traduzione || variazione da produrre`. Se traduzione o
variazione mancano, MemoNote mostra un prompt generico: non genera contenuti.

## Personalizzato

Non è un metodo: è una sequenza che scrive l'utente, eseguita alla lettera. Non
ha quindi fonti né pretese di efficacia. Serve a provare una combinazione nuova
senza toccare il motore, e a non costringere l'utente dentro i sei metodi
previsti. Sintassi: `A` unità singola, `AB` o `A+B` unità insieme, `×N`
ripetizioni, `FULL` tutta la porzione, `?` davanti per il richiamo a testo
nascosto.

## Transizioni deboli

Il collegamento tra unità è la parte che cede per prima: si ricordano i singoli
versi ma non quale segue quale. Quando l'utente valuta «Difficile» durante un
passo di collegamento, MemoNote ripete la sola coppia (`B`, `C`, `B+C`) invece
di ricominciare dalla prima unità, e segna internamente il collegamento come
debole.

Questa è una scelta di design coerente con l'idea di allenare la transizione, non
un risultato sperimentale su una soglia o un numero di ripetizioni: nessuna fonte
trovata stabilisce quante ripetizioni servano per consolidare uno specifico
passaggio. I conteggi (`reinforceRepeats`, `reinforceLinkRepeats`) restano quindi
configurabili e non vengono presentati come ottimali.

Lo stato del collegamento (`unknown`, `weak`, `acceptable`, `strong`) è interno,
non compare nell'interfaccia e vive solo nella sessione corrente: la persistenza
tra giorni appartiene al modulo di ripasso, deliberatamente fuori da qui.

## Attenzione: divergenze risolte in modo prudente

La specifica propone sequenze esatte e conteggi di esempio. La letteratura
trovata sostiene soprattutto i componenti delle sequenze, non la superiorità
universale dell'intera ricetta né di un numero di ripetizioni. Propongo e
implemento quindi motori distinti e verificabili, conteggi sempre configurabili,
nessuna dichiarazione «migliore» e nessun algoritmo di scheduling.
