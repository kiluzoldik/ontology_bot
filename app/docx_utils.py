import re
from docx import Document
from docxtpl import DocxTemplate
from pathlib import Path
from .files import make_output_filename
from .models import Foundation
from .db import SessionLocal
from collections import OrderedDict

# Маппинг полей (ключи — те, что вы передаёте в context),
# значения — список возможных русских подстрок в шаблоне (колонка "Перечень основных данных и требований")
FIELD_LABELS = {
    "object": ["объект строительства", "наименование объекта", "наименование объекта проектирования"],
    "location": ["местоположение объекта", "месторасположение объекта", "местоположение"],
    "climatology": ["климатология", "климатические условия"],
    "special_conditions": ["особые условия строительства", "особые условия"],
    "water_level": ["уровень воды", "уровень воды (м)"],
    "soil_moisture": ["влажность почвы", "влажность"],
    "bearing_capacity": ["несущая способность", "несущая способность (кпа)"],
    "frost_depth": ["глубина промерзания", "глубина промерзания (м)"],
    "gw_level": ["уровень грунтовых вод", "уровень грунтовых вод (м)"],
    # при необходимости добавьте другие маппинги
}

def _find_main_table(doc: Document):
    """
    Ищем основную таблицу шаблона, в которой есть заголовки 'Перечень основных данных' или 'Общие данные'.
    Если не найдено, возвращаем первую таблицу doc.tables[0] (если есть).
    """
    for tbl in doc.tables:
        # Берём текст всех ячеек первой двух строк и ищем ключевые слова
        sample_text = "\n".join(cell.text.strip().lower() for row in tbl.rows[:2] for cell in row.cells if cell.text)
        if "перечень основных данных" in sample_text or "содержание требований" in sample_text or "общие данные" in sample_text:
            return tbl
    # fallback: первая таблица (если шаблон ожидаемо содержит таблицу)
    return doc.tables[0] if doc.tables else None

def extract_text_from_docx(path):
    doc = Document(path)
    parts = []
    for p in doc.paragraphs:
        if p.text and p.text.strip():
            parts.append(p.text.strip())
    # Также добавить таблицы (каждая ячейка)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                txt = cell.text.strip()
                if txt:
                    parts.append(txt)
    return "\n".join(parts)

def find_field_value(text, variants):
    """
    Ищем ближайшую строку, где встречается одна из variants. 
    Ожидаем формат: "Ключ: значение" или "Ключ — значение" или "Ключ \t значение"
    Если не найдено, возвращает None.
    """
    # построим паттерны
    for v in variants:
        # regex ищет "v : value" или "v - value" либо "v\nvalue"
        pattern = re.compile(re.escape(v) + r'\s*[:\-–]\s*(.+)', flags=re.IGNORECASE)
        m = pattern.search(text)
        if m:
            val = m.group(1).strip()
            # удалим лишние постфиксы
            val = re.split(r'\n', val)[0].strip()
            if val:
                return val
        # случай, когда ключ и значение в соседних строках
        pattern2 = re.compile(re.escape(v) + r'\s*\n\s*(.+)', flags=re.IGNORECASE)
        m2 = pattern2.search(text)
        if m2:
            return m2.group(1).strip()
    return None

def extract_fields_from_docx(path):
    text = extract_text_from_docx(path)
    result = {}
    missing = []
    for key, variants in FIELD_LABELS.items():
        val = find_field_value(text, variants)
        if val:
            result[key] = val
        else:
            result[key] = None
            # отмечаем как обязательный только основные (те, которые нужны для рекомендации)
            if key in ("water_level", "soil_moisture", "bearing_capacity", "frost_depth", "gw_level", "object", "location", "climatology"):
                missing.append(key)
    return result, missing

def fill_template(template_path: str, context: dict, out_path: str = None):
    """
    Заполняет шаблон (docx таблицу) значениями из context (ключи как в FIELD_LABELS).
    Если out_path не указан — сохраняет в новый файл рядом с шаблоном.
    Возвращает путь к заполненному файлу.
    """
    doc = Document(template_path)
    table = _find_main_table(doc)
    if table is None:
        raise RuntimeError("Не найдена таблица в шаблоне для заполнения.")

    # Нормализуем контекст: оставляем только строковые значения
    norm_ctx = {k: (str(v) if v is not None else "") for k, v in (context.items())}

    # Для каждой строки таблицы пытаемся найти совпадение с LABELS и записать значение в 3-ю колонку
    for row in table.rows:
        # защищаемся от строк с меньшим числом ячеек
        if len(row.cells) < 3:
            continue
        left_cell_text = row.cells[1].text.strip().lower()  # колонка "Перечень..."
        if not left_cell_text:
            continue
        for key, labels in FIELD_LABELS.items():
            for label in labels:
                if label in left_cell_text:
                    # Заполняем третью колонку
                    row.cells[2].text = norm_ctx.get(key, "")
                    # как только нашли — не ищем другие метки в этой строке
                    break
            else:
                continue
            break

    # Сохранение: если не указан out_path — создаём рядом новый файл
    if not out_path:
        p = Path(template_path)
        out_path = str(p.with_name(p.stem + "_filled" + p.suffix))
    doc.save(out_path)
    return out_path

def append_recommendation_to_docx(docx_path: str, foundation_name: str):
    """
    Добавляет в конец основной таблицы шаблона новую строку:
    колонка 2: 'Рекомендованный фундамент', колонка 3: foundation_name
    Сохраняет изменения в том же файле.
    """
    doc = Document(docx_path)
    table = _find_main_table(doc)
    if table is None:
        # если нет таблицы — добавим просто абзац (фоллбек)
        p = doc.add_paragraph()
        p.add_run("Рекомендованный фундамент: ").bold = True
        p.add_run(str(foundation_name))
        doc.save(docx_path)
        return docx_path

    # добавляем новую строку в таблицу
    new_row = table.add_row()
    # защитимся от варианта, когда у строки меньше 3 ячеек
    # гарантируем, что есть как минимум 3 ячейки
    while len(new_row.cells) < 3:
        # add_row делает одинаковое число ячеек, но на всякий случай
        # ничего не делаем; в большинстве случаев это не потребуется
        break

    new_row.cells[1].text = "Рекомендованный фундамент"
    new_row.cells[2].text = str(foundation_name)

    doc.save(docx_path)
    return docx_path

def load_foundations_from_docx(path):
    """
    Парсер файла ИИ таблицы, фундаменты.docx — вытаскиваем большие заголовки и текст под ними.
    Упрощённо: ищем заголовки (строки, содержащие названия фондов) и берем следующий блок текста/таблицы.
    Затем сохраняем/обновляем записи в таблице foundations.
    """
    session = SessionLocal()
    doc = Document(path)
    # Простейшая логика: каждая таблица в документе можно считать описанием или спецификацией.
    # Для детальной структуры нужно кастомизировать под формат файла.
    # Здесь: если в документе есть заголовок (строка без двоеточия и длиной < 60) и далее идет таблица/параграфы — запишем как name+description.
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    i = 0
    while i < len(paragraphs):
        line = paragraphs[i]
        # простая эвристика названия: если строка содержит слово "фундамент" или "Спецификация" или короткая (< 60)
        if re.search(r'фундамент', line, re.IGNORECASE) or len(line) < 60:
            name = line
            # собираем последующие строки до пустой строки либо следующего 'заголовка'
            desc_lines = []
            j = i + 1
            while j < len(paragraphs) and not re.search(r'фундамент', paragraphs[j], re.IGNORECASE):
                # остановимся, если следующая строка явно похожа на следующий заголовок (короткая)
                if len(paragraphs[j]) < 60 and re.match(r'^[А-ЯЁ]', paragraphs[j]):
                    # возможно следующий заголовок — прервём
                    break
                desc_lines.append(paragraphs[j])
                j += 1
            description = "\n".join(desc_lines).strip()
            # добавим/обновим в БД
            if name:
                f = session.query(Foundation).filter(Foundation.name == name).first()
                if not f:
                    f = Foundation(name=name, description=description)
                    session.add(f)
                else:
                    f.description = description
            i = j
        else:
            i += 1
    session.commit()
    session.close()
