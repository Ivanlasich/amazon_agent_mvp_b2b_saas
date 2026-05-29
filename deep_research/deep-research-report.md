# AI R&D и Product Quality Analyst для marketplace-брендов

## Исполнительное резюме

Идея стартапа выглядит сильной, но в рабочем виде это не «автономный агент, который просто скрейпит Amazon и выдает советы», а **evidence-first copilot для product, quality и claims/R&D-команд бренда**. Самая надежная официальная база данных для такого продукта — seller-authenticated данные через urlSP-APIturn26view3 и, отдельно, urlCustomer Feedback APIturn26view0: Listings Items API дает доступ к данным и операциям над листингом, а Customer Feedback API — review topics и return insights, обновляемые еженедельно; при этом API работает только на английском и в ограниченном наборе маркетплейсов. citeturn26view1turn26view0turn26view2

Главное ограничение — **право на данные и условия использования контента Amazon**. Старые страницы urlPA-APIturn2search0 прямо отправляют разработчиков в urlCreators APIturn3search0, а в актуальных политиках Amazon указано, что Product Advertising Content нельзя использовать для software/application для продавцов на Amazon с целью агрегирования, анализа, извлечения или репурпозинга этого контента, а также для прямого обучения или улучшения ML/foundation models. На старых страницах PA-API видна даже несогласованность дат deprecation — часть страниц говорит про 30 апреля 2026, часть про 15 мая 2026, что само по себе сигнал: строить стратегию на PA-API как на стабильной основе для product intelligence нельзя. citeturn26view4turn2search0turn2search1turn2search2

С технической стороны пазл уже сложился: у рынка есть зрелые кирпичики для ABSA, topic modeling, embeddings/RAG, product matching, multimodal attribute extraction, ingredient-based explainability и aspect-guided summarization. Но **не видно готового open-source стека, который “из коробки” делает полный контур**: конкурентный анализ → извлечение сигналов из отзывов → сопоставление состава/claims/атрибутов → объяснимые рекомендации по улучшению продукта. Это хорошая новость: пространство для продукта есть. citeturn33view1turn34view4turn34view3turn34view2turn33view5turn35view0turn17search0turn23search5

Лучший MVP — **узкая вертикаль и узкий набор решений**, например supplements / functional beverages / beauty. В regulated-категориях конкурентное преимущество появится не от “самой умной модели”, а от **онтологии product gaps, доказательной трассировки, compliance-guardrails и связи рекомендаций с бизнес-результатами** — рейтингом, возвратами, claim compliance, conversion и скоростью product iteration. citeturn29view1turn17search0turn15search0turn15search1turn15search2turn15search3turn15search7

## Где у идеи есть реальный рынок и где проходит красная линия

Для рынка сигнал очень понятный: крупные игроки уже используют AI для работы с каталогом и отзывами. Amazon вывел на витрину AI-generated review highlights и затем добавил AI-аудиосводки по товарам; Wayfair описал aspect-guided review summarization в продакшне и выпустил крупный датасет обзоров и summary; в кейсе OpenAI + Wayfair отдельно показано, что catalog/attribute quality и supplier workflows уже дают measurable business value. Параллельно отраслевые отчеты по retail/CPG от McKinsey и Deloitte показывают, что digital+genAI дают ценность именно там, где есть интерпретация customer signal, product development и governance. citeturn13search5turn13search1turn13search17turn23search5turn23search21turn12search0turn12search1turn12search8

Но для Amazon-фокуса есть жесткая красная линия: **Amazon не дает carte blanche на конкурентный intelligence через affiliate/product advertising APIs**. По текущим политикам Associates/Creators API Amazon запрещает использовать Product Advertising Content для software, предназначенного для продавцов на Amazon, если цель — агрегировать/анализировать/извлекать/перепрофилировать контент; отдельно запрещено использовать Program Content для развития или улучшения LLM/ML-моделей. Это значит, что «competitor intelligence на Amazon» нужно строить либо на seller-owned/permissioned data, либо на legally licensed external datasets, либо на человеко-проверяемом public evidence вне запрещенного reuse-контента. citeturn26view4

Отсюда практический вывод: продукт надо позиционировать как **R&D/Product Quality Analyst для бренда**, а не как «теневой data broker по Amazon». То есть:  
бренд авторизует ваш доступ к своим данным; вы подмешиваете отзывы и листинги самой компании, возвращаемость/defects, ingredient docs, QA tickets и lawful competitor evidence; затем система строит gap analysis и recommendations с evidence links. Это соответствует рынку и намного лучше переносит legal due diligence. citeturn26view1turn26view0turn29view1turn29view2

Полезная деталь: Amazon Customer Feedback API уже отдает не сырой поток отзывов, а **topics с позитивной/негативной составляющей и trend view**, то есть Amazon сам легитимирует тему «review topic intelligence». Но из доступных официальных фрагментов неясно, можно ли через этот API legally/operationally анализировать произвольные competitor ASINs или доступ в практике ограничен своим набором прав и data scope. Это один из ключевых product/legal unknowns, который нужно валидировать до разработки GTM. citeturn26view0turn26view2

## Источники данных и методический стек

Если смотреть на задачу как на research program, нужны не одна модель и не один агент, а **четыре связанных слоя**: ingestion, extraction, evidence graph и recommendation engine. Входные каналы разделяются на seller-owned facts, customer feedback, lawful competitor evidence и regulatory constraints. Это важно потому, что исследования показывают: отзывы действительно содержат полезную информацию о свойствах товара, но как источник “фактов о продукте” они ненадежны без нормализации и явного разделения типов evidence. В исследовании 2024 года по review-as-source авторы вручную показали типовые ошибки: люди обсуждают другой продукт, пишут контекстно-зависимые или приблизительные значения, а иногда формулируют желаемые свойства, а не реальные спецификации. citeturn29view0turn30view0turn30view1

### Какой data stack выглядит наиболее здраво

| Источник | Что дает | Для чего годится | Ограничения |
|---|---|---|---|
| Seller-authenticated urlListings Items APIturn26view1 | Детали листинга, preview errors, create/update flows | Truth source по own catalog, атрибуты, remediation loop | Только свои товары/аккаунт; не competitor intelligence |
| Seller-authenticated urlCustomer Feedback APIturn26view0 | Review topics, return insights, month-on-month trends | VOC/gap mining, early-warning on defects | Weekly refresh, English-only, scope доступа нужно валидировать |
| Внутренние данные бренда | Returns, tickets, QA, VOC, formulation docs | Root-cause analysis и actionability | Доступность зависит от клиента |
| urlCreators API docsturn3search0 / legacy urlPA-API docsturn2search0 | Product Advertising Content | Affiliate/content surfaces | Неподходящая правовая база для seller intelligence и ML improvement |
| Public competitor evidence / licensed providers | Public PDP signals, pricing/shelf analytics | Benchmarking и market delta | Scraping/legal risk; data rights нужно проектировать отдельно |

Таблица выше опирается на официальные документы Amazon по SP-API, Customer Feedback API и Associates/Creators license. Особенно важно, что ограничения в policy описаны не как “best practice”, а как условия лицензии. citeturn26view1turn26view0turn26view4turn2search0turn3search1

### Какие NLP/IR методы здесь реально нужны

В research-ландшафте для такой системы складывается следующий стек. **ABSA** остается базовым слоем для извлечения аспектов и полярности; SemEval-2014 по-прежнему задает стандарт задачи, а современные OSS-инструменты вроде PyABSA и SetFitABSA покрывают supervised и few-shot сценарии. Для discovery-режима полезны unsupervised/grouping-подходы вроде extra-model и BERTopic. Для фактов каталога нужны attribute-value extraction и open-world attribute mining: MAVE, OA-Mine, multimodal generative extraction, lifelong AVE и ingredient-based attribute extraction. Для конкурентного сопоставления — product/entity matching через Ditto и WDC Products. Для объяснимости и поискового слоя — sentence-transformers, rerankers и traceable retrieval. Для итогового user-facing output — aspect-guided summarization и evidence-grounded generation. citeturn6search1turn33view1turn22search1turn24search2turn34view3turn35view0turn35view1turn7search5turn7search4turn31search1turn23search5turn33view5turn8search2turn34view2

По evaluation логика тоже не должна быть “одна метрика на все”. Для aspect extraction и polarity в литературе доминируют precision/recall/F1 и accuracy; для multilingual sentiment MARC прямо аргументирует MAE как более уместную метрику для ordinal star ratings; для summarization типичны ROUGE/BERTScore плюс human/A-B evaluation; для entity matching используются precision/recall/F1 на matched pairs. В продакшне этого недостаточно — я бы добавлял evidence coverage, contradiction rate, recommendation acceptance rate и downstream business deltas. Первые группы метрик подтверждаются литературой, вторая группа — это уже продуктовая рекомендация. citeturn6search1turn20search5turn23search5turn16search7turn8search5

### Таксономия product gaps, которая подойдет для MVP

Для MVP я бы не пытался строить “свободный brainstorming-агент”, а ввел **жесткую таксономию product gaps**. Наиболее практичная структура:

- **Formula / composition** — вкус, эффективность, переносимость, ingredient omissions, unwanted additives.  
- **Claims / labeling** — unsupported or risky health/beauty claims, mismatch claims vs ingredients, packaging compliance.  
- **Packaging / format** — leak, breakage, opening difficulty, portioning, portability, resealability.  
- **Sensory / performance** — texture, smell, dissolution, battery life, durability, noise, etc.  
- **Value architecture** — pack size, serving count, price-per-use, bundle/value complaints.  
- **Listing / discoverability** — missing attributes, poor titles/images, mismatch between PDP and real use.  
- **Returns / defects / logistics** — defect-like complaints, shipping damage, confusion-driven returns.  
- **Variant confusion** — blended reviews across variants or mentions of “not this exact product”.

Эта структура не является формально “стандартом отрасли”; это мой синтез из исследований по review mining, return prediction, query generation, ingredient-based explainability и compliance-документов FDA/FTC/Amazon. На практике именно такая таксономия лучше всего связывает customer signal с внутренними командами — R&D, QA, regulatory, packaging и catalog ops. citeturn29view1turn29view2turn17search0turn29view0turn15search0turn15search1turn15search2turn15search3turn15search7

## Исследовательский ландшафт, датасеты и полезный prior art

### Академические статьи

| Статья | Год | Venue | Методы | Датасет / материал | Ссылка |
|---|---:|---|---|---|---|
| SemEval-2014 Task 4: Aspect Based Sentiment Analysis | 2014 | SemEval | Постановка ABSA, aspect terms/categories, polarity | Laptop / Restaurant reviews | urlACL Anthologyturn6search1 |
| MAVE: A Product Dataset for Multi-source Attribute Value Extraction | 2022 | WSDM | Multi-source AVE, evidence spans | 2.2M product profiles, 3M annotations | urlACM DOIturn8search7 |
| OA-Mine: Open-World Attribute Mining for E-Commerce Products with Weak Supervision | 2022 | The Web Conference | Open-world attribute mining, weak supervision | E-commerce product titles | urlACM DOIturn31search1 |
| Large Scale Generative Multimodal Attribute Extraction for E-commerce Attributes | 2023 | ACL Industry | Multimodal QA-style generative extraction | Production e-commerce catalog | urlACL Anthologyturn7search5 |
| Knowledge-selective pretraining for attribute value extraction | 2023 | Amazon Science publication | Knowledge-selective pretraining for AVE | Product profiles | urlAmazon Scienceturn7search4 |
| Towards Life-Long Attribute Value Extraction for E-Commerce Product Catalog | 2024 | Findings of ACL | Lifelong / continual AVE | E-commerce product catalog | urlACL Anthology PDFturn7search1 |
| Why do customers return products? Using customer reviews to predict product return behaviors | 2024 | CHIIR | BERT-based review encoding for return reasons | Customer reviews + return reasons | urlAmazon Scienceturn13search0 |
| Product Reviews as Source for Extracting Product Information – Lessons Learned | 2024 | SIGIR eCom Workshop | Manual audit of review-derived product facts | 1,500 laptop reviews / 50 products | urlSIGIR eCom PDFturn17search7 |
| Beauty Beyond Words: Explainable Beauty Product Recommendations Using Ingredient-Based Product Attributes | 2024 | Public research paper | Ingredient-based attribute extraction, explainable recs | Beauty/skincare catalog | urlAmazon Scienceturn17search0 |
| End-to-End Aspect-Guided Review Summarization at Scale | 2025 | EMNLP Industry | ABSA + guided LLM summarization + real-time deployment | 11.8M reviews / 92k products | urlACL Anthologyturn23search5 |

Эта таблица покрывает почти весь research contour, который нужен вашему продукту: ABSA, product attribute extraction, open-world mining, return reasons, review summarization и explainable recommendation. Особенно полезны три линии: MAVE как образец evidence-level extraction, OA-Mine как образец attribute discovery, и Wayfair 2025 как образец production deployment review intelligence. citeturn6search1turn8search7turn31search1turn7search5turn7search4turn7search1turn29view1turn29view0turn17search0turn23search5

### Датасеты

| Датасет | Что внутри | Зачем нужен | Важные caveats | Ссылка |
|---|---|---|---|---|
| Amazon Reviews 2023 | 571.54M reviews, 48.19M items, metadata, graphs | Embeddings, review mining, retrieval, benchmarking | Очень большой; нужен сильный data infra | urlDataset pageturn8search3 |
| MARC | 6 языков, balanced 5-star reviews | Multilingual sentiment / transfer | Это coarse sentiment, не ABSA | urlAmazon Scienceturn20search2 |
| MAVE | 3M attribute-value annotations, evidence spans | AVE, ingredient/claim extraction patterns | Репозиторий выкладывает labels; полный датасет нужно собирать из Amazon Review Data 2018 | urlGitHub repoturn21search2 |
| WDC Products | Real-world product offers and matching benchmark | Product matching / competitor matching | Не Amazon-specific, но отлично подходит для canonicalization | urlWDC Productsturn8search2 |
| Wayfair customer reviews / product summaries | 11.8M reviews, 92k products, extracted aspects/summaries | Guided summarization и evidence-grounding | Home/furniture domain, не Amazon | urlHF collectionturn23search0 |
| WANDS | Query-product relevance + rich product metadata | Search/relevance and feature engineering | Тоже не Amazon, но хороший proxy для PDP/search layer | urlWayfair tech blogturn23search2 |

По datasets видно важную вещь: **универсальный foundation corpus для review mining уже есть**, а узкие bottlenecks сидят в evidence quality и domain adaptation. Сильнее всего для вашего use case выглядят связки Amazon Reviews 2023 + MAVE + WDC Products + собственные annotation projects. Отдельно полезно, что MARC дает многоязычную основу, но русскоязычных Amazon-specific и официальных датасетов в открытом доступе я не нашел. citeturn8search3turn8search6turn20search2turn20search4turn35view1turn8search2turn23search0turn23search2

### Отраслевые отчеты, блоги и патенты

Как industry signal, наиболее полезны официальные материалы от urlMcKinseyturn12search0 и urlDeloitteturn12search1: они не валидируют ваш use case буквально, но подтверждают, что retail/CPG-компании ждут выгоды от AI в product development, customer understanding и governance-heavy workflows. Практические implementation references дают urlAbout Amazon про AI review highlightsturn13search1, urlAbout Amazon про generative AI в customer reviewsturn13search5, urlHugging Face про SetFitABSAturn22search1, urlWayfair extra-model blogturn24search1 и urlOpenAI × Wayfair case studyturn23search21. citeturn12search0turn12search1turn12search8turn13search1turn13search5turn22search1turn24search1turn23search21

По patent prior art картина тоже ясна. Уже давно существуют патенты на summarizing reviews, product image information extraction и comparison-chart-style use of review keywords. Для вас это означает, что generic идея «суммировать отзывы и показывать ключевые темы/сравнения» как moat слабая; реальный moat должен жить в domain ontology, compliant evidence graph, closed-loop workflow и proprietary outcome data. citeturn28view0turn28view1turn28view2

Русскоязычные источники есть, но они в основном **methodological, а не Amazon-primary**. Из полезного: русскоязычные обзоры на Habr по ABSA и русским датасетам, кейсы автоматизации работы с отзывами, а на CyberLeninka — более академические материалы по мэтчингу товаров и LLM-автоматизации отзывов на маркетплейсах. Для понимания локального рынка и language adaptation это пригодно, но как правовая/платформенная база для Amazon — нет. citeturn14search1turn14search2turn14search3turn14search6turn14search10turn14search14

## Open-source стек и что из него реально брать в продукт

### Репозитории и инструменты

| Название | Язык / стек | Лицензия | Что закрывает | Зрелость | Ссылка |
|---|---|---|---|---|---|
| Selling Partner API SDK | Multi-language: Java, JS, PHP, Python, C# | Apache-2.0 | Официальный доступ к SP-API | Официальный SDK | urlGitHub repoturn9search7 |
| PyABSA | Python | MIT | ABSA, ATE/APC/ATEPC, checkpoints, datasets | Production-capable OSS | urlGitHub repoturn9search0 |
| SetFit / SetFitABSA | Python | Apache-2.0 | Few-shot ABSA и text classification | Очень полезен для low-label MVP | urlGitHub repoturn32search0 |
| BERTopic | Python | MIT | Topic modeling, guided/dynamic/hierarchical topics | Production-capable OSS | urlGitHub repoturn9search5 |
| sentence-transformers | Python | Apache-2.0 | Embeddings, reranking, semantic search | Production-capable OSS | urlGitHub repoturn9search2 |
| Ditto | Python | MIT | Product/entity matching | Research-to-production bridge | urlGitHub repoturn10search0 |
| OA-Mine | Python | Apache-2.0 | Open-world attribute discovery | Research code | urlGitHub repoturn31search14 |
| extra-model | Python | MIT | Unsupervised aspect extraction/grouping | Production-proven vendor OSS | urlGitHub repoturn24search0 |
| PaddleOCR | Python/C++ stack | Apache-2.0 | OCR for labels, packaging, nutrition panels | Mature infrastructure OSS | urlGitHub repoturn18search5 |
| docTR | Python | OSS | OCR from PDFs/images/webpages | Good lightweight OCR option | urlGitHub repoturn18search0 |
| Haystack | Python | Apache-2.0 | Agent/RAG orchestration | Production-ready orchestration | urlGitHub repoturn18search7 |
| Label Studio | Python/web | Apache-2.0 | Human annotation and evaluation | Essential for HITL/fine-tuning | urlGitHub repoturn18search6 |

Maturity в таблице — это аналитическая оценка на основе официальных repo/docs, release activity и явных production claims. Например, SP-API SDK — официальный SDK Amazon; Haystack прямо позиционируется как production-ready orchestration framework; Wayfair extra-model имеет публичный production-use claim на миллионах отзывов; OA-Mine — полезный research repo, но не готовый продуктовый компонент. citeturn33view0turn33view1turn34view4turn34view3turn34view2turn33view5turn35view0turn33view2turn33view3turn33view4turn34view1turn24search1turn24search2

### Что я бы действительно взял в MVP

Для MVP не нужен “весь zoo”. Я бы собрал стек так:

- **Ingestion и remediation** — official SP-API SDK.  
- **ABSA baseline** — PyABSA или SetFitABSA, в зависимости от объема разметки.  
- **Discovery layer** — BERTopic + extra-model, чтобы без заранее жесткого словаря видеть emergent complaints.  
- **Embeddings / retrieval / explanation** — sentence-transformers + reranker.  
- **Product matching** — Ditto или equivalent sentence-pair matcher поверх WDC-style evaluation.  
- **OCR / labels** — PaddleOCR или docTR для состава, Supplement Facts / Nutrition Facts / packaging claims.  
- **Orchestration** — Haystack либо собственный явный DAG; не рекомендую слишком рано делать “свободного агента”.  
- **HITL / eval** — Label Studio.  

Именно такой стек дает контролируемую систему, где каждый шаг можно тестировать отдельно. Это куда полезнее, чем one-shot agent, который читает конкурентные страницы и галлюцинирует советы. citeturn33view0turn33view1turn32search7turn34view3turn24search2turn34view2turn33view5turn33view3turn34view0turn33view4turn34view1

## Референсная архитектура и MVP-пайплайн

### Референсная архитектура

```mermaid
flowchart LR
    A[Seller-authenticated Amazon data\nSP-API Listings / Customer Feedback API] --> B[Ingestion & normalization]
    C[Brand internal data\nreturns / QA / tickets / formulation docs] --> B
    D[Lawful competitor evidence\npublic PDP captures / licensed shelf data] --> B
    E[Packaging images / labels / PDFs] --> F[OCR + structure extraction]

    B --> G[Catalog fact store]
    F --> G

    B --> H[Review ingestion]
    H --> I[ABSA + topic mining]
    G --> J[Attribute / ingredient / claims extractor]
    D --> K[Product matching / canonicalization]

    I --> L[Evidence graph]
    J --> L
    K --> L
    G --> L

    L --> M[Gap taxonomy scorer]
    L --> N[RAG / retrieval layer]
    M --> O[Recommendation planner]
    N --> O

    O --> P[Compliance rules]
    P --> Q[Human approval UI]
    Q --> R[Action package\nR&D / packaging / listing / claims fixes]

    L --> S[Monitoring & evaluation]
    R --> S
```

Такая архитектура лучше всего соответствует найденным источникам: seller-owned catalog truth идет от SP-API; review insights и return signals усиливают VOC; OCR нужен для ingredient/label extraction; evidence graph нужен, потому что MAVE показывает важность span-level evidence, а исследование про reviews-as-source прямо предупреждает, что review text нельзя смешивать с catalog truth без типизации источника. Guided summarization и return prediction показывают, что downstream value появляется именно после этого слоя нормализации. citeturn26view1turn26view0turn35view1turn29view0turn29view1turn23search5turn17search0

### Архитектура доказательной рекомендации

```mermaid
flowchart TD
    A[Catalog facts\nown SKU attributes] --> X[Recommendation object]
    B[Review evidence\naspect, polarity, snippet, topic frequency] --> X
    C[Competitor delta\nmatched SKU, comparable attributes, claims] --> X
    D[Regulatory rules\nFDA / FTC / Amazon policies] --> X
    E[Business goals\nreturns, rating, margin, velocity] --> X

    X --> Y[Hypothesis\nwhat to change]
    X --> Z[Confidence\nwhy we believe this]
    X --> W[Traceability\nlinks to evidence]
    X --> V[Route owner\nR&D / QA / compliance / catalog]
```

Ключевая мысль: рекомендация должна быть не “LLM says”, а объектом с полями **evidence, confidence, owner и route-to-action**. Это особенно критично для supplements/beauty/food, где claim suggestions без regulatory grounding могут создавать реальный legal risk. Официальные материалы FDA, FTC и Amazon прямо подтверждают, что claims, labeling и restricted categories требуют отдельного governance layer, а не просто красивой summary. citeturn15search0turn15search1turn15search2turn15search3turn15search6turn15search7

### Какой MVP я бы делал первым

Я бы запускал MVP в три фазы.

**Фаза narrow vertical.** Выбрать одну категорию с богатой отзывной семантикой и high-actionability: sports nutrition, functional beverages, beauty/skincare. Supplements и beauty особенно интересны, потому что там composition/claims/ingredient reasoning дает больше добавленной стоимости, чем обычный price/SEO tooling. citeturn17search0turn15search0turn15search1turn15search2turn15search3

**Фаза evidence-first.** На первом релизе система должна решать четыре задачи:  
собрать own-SKU feedback и listing facts; извлечь aspect/topic complaints; сопоставить competitor products по canonical attributes; выдать только те рекомендации, где есть explicit evidence trail. Любые предложения без evidence должны маркироваться как hypothesis, а не action. Это не только улучшает trust, но и соответствует выводам работ о шуме и некорректности review-derived facts. citeturn29view0turn30view1turn35view1

**Фаза closed loop.** После human approval система должна создавать action package: “какой атрибут улучшить”, “какой claim убрать/смягчить”, “какую картинку/инфографику добавить”, “какой variant split нужен”, “какие формулировки в PDP misleading”. Затем вы измеряете изменение topic mix, return reasons, rating delta и remediation speed. Именно этот loop превращает инструмент из research demo в moat. citeturn29view1turn26view0turn23search21

## Compliance, мониторинг и коммерческие moats

### Guardrails без которых продукт опасен

Для regulated категорий guardrails — это не nice-to-have. У FDA есть отдельные требования к Supplement Facts / Nutrition Facts и пределы по cosmetic claims; у FTC — guidance по health-related advertising claims; у Amazon — restricted products policies, specific category compliance pages и отдельные ограничения на использование customer reviews в ad/store contexts. Плюс у Amazon нулевая терпимость к manipulative reviews. Если ваш агент будет генерировать советы по claim rewriting, он обязан проверять, не переходит ли текст из permissible marketing language в unsupported health claim или misleading regulatory language. citeturn15search0turn15search1turn15search2turn15search3turn15search6turn15search7turn5search3turn5search4turn5search5turn5search7

Практически это означает три слоя защиты:  
**rules before LLM** — hard filters по запрещенным claim patterns;  
**evidence during generation** — recommendation prompt only over retrieved evidence;  
**human approval after generation** — особенно для formula/claims/legal copy.  
Если этого нет, риск ложных и юридически опасных рекомендаций слишком высок. Это не абстрактная осторожность, а прямое следствие regulatory docs и platform policies. citeturn15search1turn15search2turn15search3turn15search7turn26view4

### Что мониторить в продакшне

Я бы разделил мониторинг на четыре класса.

**Model quality** — aspect F1, attribute extraction exactness, matching precision, summary faithfulness, contradiction rate. Это следует из академической метрик-логики ABSA/AVE/matching/summarization. citeturn6search1turn20search5turn8search5turn23search5turn16search7

**Evidence quality** — доля рекомендаций с attachable evidence, доля evidence conflicts, доля stale competitor captures, доля “review says / catalog says differently”. Это особенно важно, потому что reviews часто содержат контекстно-зависимые или неточные утверждения. citeturn29view0turn30view1

**Compliance quality** — rule-fire rate, rejected recommendations by compliance reviewer, claim-risk incidents, review-policy-related incident count. Для food/supplements/beauty это must-have KPI. citeturn15search1turn15search2turn15search3turn15search6turn5search4

**Business outcomes** — rating uplift by aspect, returns/defect reduction, PDP remediation cycle time, recommendation adoption rate, change-in-topic distribution after action. Amazon Science work по return reasons и кейс OpenAI × Wayfair поддерживают идею, что именно feedback-driven operational deltas — правильный downstream north star. citeturn29view1turn23search21

### Где здесь настоящий moat

Рядом уже стоят полезные, но другие по сути решения: urlHelium 10turn19search0, urlJungle Scoutturn19search1, urlKeepaturn19search2, urlDataWeaveturn19search3. Их официальные описания крутятся вокруг keyword research, pricing, sales intelligence, share of search, availability, shelf analytics и historical price tracking. Это хороший adjacent market map, но не полноценный R&D/product-improvement copilot. citeturn19search0turn19search1turn19search2turn19search3

Поэтому сильные moats я вижу такими:

Во-первых, **vertical ontology**: category-specific vocabulary для ingredients, sensory outcomes, pack formats, failure modes и claim classes. Это особенно защищает вас в supplements/beauty/functional foods. citeturn17search0turn15search0turn15search1

Во-вторых, **evidence graph**, где recommendation связана со span-уровнем evidence, matched competitor и regulatory rule. Большинство seller tools дают dashboard; мало кто дает доказательную трассировку до R&D action. citeturn35view1turn29view0turn28view0

В-третьих, **closed-loop outcome data**: какие recommendations реально приняли, что изменили в составе/упаковке/PDP, как изменились returns, topics, conversion, compliance incidents. Именно это со временем создаст proprietary data flywheel. citeturn29view1turn23search21

В-четвертых, **compliance-native UX**. В рынках с health/beauty claims право и platform policy — часть core product, а не юридический appendix. Здесь moat часто сильнее, чем у еще одной LLM-обертки над отзывами. citeturn15search1turn15search2turn15search3turn26view4

## Что я считаю самым разумным стартом и какие остаются открытые вопросы

Если бы я выбирал стартовую конфигурацию, то делал бы продукт так:  
узкая regulated вертикаль; first-party data через SP-API и внутренние брендовые данные; lawful competitor layer; жесткая taxonomy и evidence graph; human approval; KPI на returns/rating/remediation speed. Это даст реальный продукт, а не demo-агента. citeturn26view1turn26view0turn29view1turn29view0turn17search0turn23search21

С исследовательской стороны идея очень жизнеспособна. Есть качественная академическая база, есть production examples от Amazon и Wayfair, есть mature OSS-компоненты, и есть рыночная пустота между analytics/SEO tools и настоящим product-quality intelligence. С юридической стороны идея требует дисциплины: нельзя опираться на запрещенный reuse контента Amazon и нельзя путать review-language с verified product fact. Если архитектура это учитывает, проект выглядит не как “эксперимент”, а как потенциально сильный B2B SaaS/AI analyst для marketplace brands. citeturn13search5turn23search5turn33view1turn34view3turn34view2turn33view5turn26view4turn29view0

### Открытые вопросы и ограничения

Наиболее важные неизвестные такие. Во-первых, из доступных официальных фрагментов неясен точный legal/operational scope Customer Feedback API относительно competitor ASIN access — это надо отдельно валидировать в Amazon ecosystem. Во-вторых, старые страницы PA-API показывают разную дату deprecation, поэтому ориентироваться надо на актуальные license terms, а не на legacy banners. В-третьих, MAVE в открытом репозитории публикует labels, а полный reconstructed dataset требует отдельной сборки из Amazon Review Data 2018. В-четвертых, русскоязычные открытые материалы по теме есть, но они в основном методологические и не дают официальной Amazon-specific правовой базы. citeturn26view0turn26view4turn2search0turn2search1turn35view1turn14search1turn14search2turn14search3