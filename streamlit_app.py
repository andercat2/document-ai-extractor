from pathlib import Path

import pandas as pd
import streamlit as st

from passport_automation.paths import DEFAULT_OUTPUT_DIR_NAME
from passport_automation.pipeline import run_pipeline


st.set_page_config(page_title="Document AI: OCR паспортов", layout="wide")

st.title("Document AI · оцифровка технических документов")
st.caption("Локальный конвейер: PDF, OCR, извлечение полей, проверка и структурированные выгрузки.")
st.info("VLM + LLM resolver: демонстрационная архитектура, в текущий runtime не подключён.")

default_input = Path("./examples/generated").resolve()
default_output = Path(f"./{DEFAULT_OUTPUT_DIR_NAME}").resolve()

col1, col2 = st.columns(2)
with col1:
    input_dir = Path(
        st.text_input("Папка с PDF-паспортами", value=str(default_input))
    ).expanduser()
with col2:
    output_dir = Path(
        st.text_input("Папка для результата", value=str(default_output))
    ).expanduser()

render_scale = st.slider("Масштаб рендера PDF", min_value=1.5, max_value=3.0, value=2.0, step=0.25)
skip_regex = st.text_input(
    "Шаблон пропуска служебных файлов",
    value=r"(Задача\s*1|Разбор|Экранная форма|^refr\.pdf$)",
)

if st.button("Запустить обработку", type="primary"):
    with st.spinner("Идет OCR и сборка выгрузки..."):
        summary = run_pipeline(
            input_dir=input_dir.resolve(),
            output_dir=output_dir.resolve(),
            render_scale=render_scale,
            skip_regex=skip_regex,
        )
    st.success(
        f"Готово: обработано {summary['documents_processed']} документов, "
        f"на ручную проверку помечено {summary['documents_flagged']}."
    )

documents_csv = output_dir / "documents.csv"
report_html = output_dir / "review_report.html"
serials_csv = output_dir / "serial_numbers.csv"
bindings_html = output_dir / "Карточки_привязки.html"

if documents_csv.exists():
    st.subheader("Сводная таблица")
    df = pd.read_csv(documents_csv)
    st.dataframe(df, use_container_width=True)

    if report_html.exists():
        st.markdown(f"[Открыть HTML-отчет]({report_html.as_uri()})")
    if serials_csv.exists():
        st.markdown(f"[Открыть таблицу заводских номеров]({serials_csv.as_uri()})")
    if bindings_html.exists():
        st.markdown(f"[Открыть карточки ручной привязки]({bindings_html.as_uri()})")

    flagged = df[df["review_flag_count"] > 0]
    st.subheader("Документы с замечаниями")
    if flagged.empty:
        st.info("Все документы прошли базовую автоматическую проверку.")
    else:
        st.dataframe(flagged, use_container_width=True)
