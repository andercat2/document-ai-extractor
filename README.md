<div align="center">
  <img src="assets/document_ai_logo.svg" width="620" alt="Document AI">

  # Document AI Extractor

  Локальный сервис для извлечения ключевых полей из технических PDF-документов,
  проверки результатов и экспорта в Excel, CSV, JSON и HTML.

  [![Tests](https://github.com/andercat2/document-ai-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/andercat2/document-ai-extractor/actions/workflows/ci.yml)
  ![Python](https://img.shields.io/badge/Python-3.10--3.12-3776AB?logo=python&logoColor=white)
  ![Local first](https://img.shields.io/badge/data-local--first-0877c9)
  ![License](https://img.shields.io/badge/license-MIT-2ea44f)
</div>

## Интерфейс

![Демонстрационный интерфейс Document AI](docs/images/gui-demo.png)

> Демо GUI на полностью синтетическом документе. Метка `VLM + LLM · ДЕМО` означает архитектурную точку расширения: Qwen2.5-VL и Llama сейчас не участвуют в рабочем runtime.

![Демонстрационный отчет после обработки](docs/images/report-demo.png)

> HTML-отчет для проверки распознанных полей, качества OCR и сформированных артефактов. Показанные реквизиты вымышлены.

## Что уже работает

| Возможность | Статус |
|---|---|
| PDF с текстовым слоем и сканированные PDF | Готово |
| OCR: Apple Vision, RapidOCR, PaddleOCR, Windows OCR | Готово |
| Извлечение реквизитов и технических блоков | Готово, эвристики + опциональная семантика |
| Проверки качества и флаги ручной верификации | Готово |
| Штрихкоды и нанесение на копии PDF | Готово |
| Excel, CSV, JSON и HTML | Готово |
| Desktop GUI и Streamlit-интерфейс | Готово |
| Qwen2.5-VL-7B + Llama 3.1 8B resolver | Демо-архитектура, не подключено |

## Архитектура

```mermaid
flowchart LR
    A[PDF documents] --> B{Usable text layer?}
    B -->|yes| C[Native text extraction]
    B -->|no| D[Render pages]
    D --> E[Local OCR backend]
    C --> F[Normalization and reading order]
    E --> F
    F --> G[Field and table extractors]
    G --> H[Validation and review flags]
    H --> I[Excel / CSV / JSON / HTML]
    H --> J[Barcode and stamped PDF]

    D -. demo .-> K[Adaptive crops]
    K -. Qwen2.5-VL-7B .-> L[Visual candidates + evidence]
    L -. Llama 3.1 8B .-> M[Resolver and field confidence]
    M -. planned merge .-> H
```

Рабочая ветка сначала использует существующий текстовый слой PDF. Если он непригоден, страницы рендерятся и передаются локальному OCR. После нормализации извлекаются поля, запускаются проверки, а сомнительные значения получают флаги для ручного просмотра.

Пунктирная ветка показывает планируемый VLM/LLM-слой. Она намеренно не выдается за готовую функцию.

## Быстрый старт

Требуется Python 3.10-3.12.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Создайте безопасный синтетический паспорт и обработайте его:

```bash
python examples/generate_demo_document.py
python main.py \
  --input-dir examples/generated \
  --output-dir demo_output
```

Desktop GUI:

```bash
python desktop_app.py
```

Streamlit GUI:

```bash
streamlit run streamlit_app.py
```

## Результаты обработки

В каталоге результата создаются:

- `documents.xlsx`, `documents.csv`: сводные поля документов;
- `parts_registry.xlsx`, `parts_registry.csv`: извлеченные позиции и характеристики;
- `results.json`: полный структурированный результат;
- `review_report.html`: визуальный отчет для проверки;
- `serial_numbers.csv`: заводские номера отдельными строками;
- `Штрихкоды_документов/`: Code 128 для каждого документа;
- `Паспорта_со_штрихкодом/`: копии PDF с нанесенными штрихкодами.

## OCR-бэкенды

Режим `auto` выбирает доступный локальный механизм:

- macOS: Apple Vision, затем RapidOCR;
- Windows: PaddleOCR или Windows OCR, затем RapidOCR;
- Linux: RapidOCR.

Можно выбрать backend явно через `--ocr-backend`. Внешний облачный API для базового конвейера не требуется.

## Семантический слой

Для классификации нетипичных строк можно установить дополнительную модель:

```bash
pip install -r requirements-transformers.txt
export PASSPORT_USE_TRANSFORMER_BLOCKS=1
```

По умолчанию используется `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`. Для изолированного контура модель следует скачать заранее и указать локальный путь в `PASSPORT_TRANSFORMER_MODEL`.

## Приватность

Репозиторий не содержит реальных производственных документов, результатов их распознавания или учетных баз. Демонстрационный PDF генерируется локально и содержит только вымышленные данные.

`.gitignore` блокирует PDF, таблицы, JSON, архивы, локальные модели и каталоги результатов. Перед любой публикацией все равно следует запускать проверку секретов и просматривать список отслеживаемых файлов.

## Тесты

```bash
python -m unittest discover -s tests -v
```

Smoke-тест создает временный синтетический PDF, прогоняет полный конвейер и проверяет формирование основных артефактов. GitHub Actions запускает тесты на Python 3.10, 3.11 и 3.12.

## Ограничения

- эвристическое извлечение зависит от структуры и качества исходного документа;
- итоговые данные с низкой уверенностью требуют ручной проверки;
- VLM/LLM resolver пока описан только как следующий этап архитектуры;
- для промышленного внедрения требуется отдельный размеченный набор и измерение точности по каждому полю.

## Лицензия

[MIT](LICENSE)
