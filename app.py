import streamlit as st
import asyncio
import statistics
import re
import pandas as pd
from wb_connector.server import wb_search
import os

os.environ["MARKETPLACE_HEADLESS"] = "true"
os.environ["CHROME_BINARY"] = "/usr/bin/chromium"

st.set_page_config(page_title="Анализатор цен WB", layout="wide")

st.title("🕵️‍♂️ Универсальный анализатор аномалий цен")
st.markdown("Система автоматически подбирает эталоны на основе рейтинга и отзывов. Ваша задача — проверить их и запустить анализ.")

if "search_results" not in st.session_state:
    st.session_state.search_results = None

# --- БЛОК ПОИСКА ---
with st.container():
    query = st.text_input("🔍 Введите название товара:", placeholder="Например: Гирлянда на елку 20 метров")
    if st.button("Искать на WB", type="primary"):
        if query:
            with st.spinner("Собираем данные с Wildberries (может занять 10-15 секунд)..."):
                try:
                    results = asyncio.run(wb_search(query, page=1))
                    if results and results.items:
                        st.session_state.search_results = results.items[:30] 
                        st.success(f"Успешно найдено {len(results.items)} товаров!")
                    else:
                        st.warning("Товары не найдены.")
                except Exception as e:
                    st.error(f"Ошибка при парсинге: {e}")

# --- БЛОК РЕЗУЛЬТАТОВ ---
if st.session_state.search_results:
    st.divider()
    st.subheader("Шаг 2: Проверка эталонов, предложенных системой")
    
    df_data = []
    for i, item in enumerate(st.session_state.search_results):
        # Используем правильные поля: review_rating и feedbacks
        rating = getattr(item, 'review_rating', 0.0) or 0.0
        reviews = getattr(item, 'feedbacks', 0) or 0
        
        df_data.append({
            "ID": i,
            "Выбрать": False,
            "Рейтинг": float(rating),
            "Отзывы": int(reviews),
            "Цена (₽)": item.price_rub,
            "Название": item.name,
            "Ссылка": item.url
        })
    
    df = pd.DataFrame(df_data)
    
    # --- АЛГОРИТМ АВТОВЫБОРА ЭТАЛОНОВ ---
    # 1. Фильтруем товары: рейтинг >= 4.0 и отзывов >= 5
    quality_items = df[(df["Рейтинг"] >= 4.0) & (df["Отзывы"] >= 5)].copy()
    
    # 2. Сортируем по количеству отзывов (самые популярные сверху)
    quality_items = quality_items.sort_values(by="Отзывы", ascending=False)
    
    # 3. Берем топ-3 ID для автовыбора
    auto_selected_ids = quality_items.head(3)["ID"].tolist()
    
    # 4. Ставим галочки на этих товарах
    df.loc[df["ID"].isin(auto_selected_ids), "Выбрать"] = True

    # Показываем пояснение для менеджера
    if auto_selected_ids:
        st.info(f"🤖 **Система предлагает {len(auto_selected_ids)} эталона!** Они выбраны, потому что имеют хороший рейтинг (≥4.0) и много отзывов. Вы можете отменить выбор, сняв галочку в таблице.")
    else:
        st.warning("⚠️ Система не нашла товаров с хорошим рейтингом и отзывами. Выберите эталоны вручную в таблице ниже.")

    # Отображаем таблицу (заменили use_container_width на width='stretch')
    edited_df = st.data_editor(
        df,
        column_config={
            "Выбрать": st.column_config.CheckboxColumn(required=True),
            "Рейтинг": st.column_config.NumberColumn(format="⭐ %.1f"),
            "Отзывы": st.column_config.NumberColumn(format="%d шт."),
            "Цена (₽)": st.column_config.NumberColumn(format="%d ₽"),
            "Ссылка": st.column_config.LinkColumn("Ссылка", display_text="Открыть")
        },
        hide_index=True,
        width='stretch',
        disabled=["ID", "Рейтинг", "Отзывы", "Цена (₽)", "Название", "Ссылка"]
    )
    
    selected_rows = edited_df[edited_df["Выбрать"] == True]
    
    if not selected_rows.empty:
        st.write(f"📌 Подтверждено эталонов: **{len(selected_rows)}**")
        
        if st.button("🚨 Найти аномалии", type="primary"):
            selected_items = [st.session_state.search_results[row["ID"]] for _, row in selected_rows.iterrows()]
            
            ref_prices = [item.price_rub for item in selected_items]
            median_ref_price = statistics.median(ref_prices)
            
            keywords = set()
            for item in selected_items:
                words = re.findall(r'[a-zA-Zа-яА-Я0-9]+', item.name)
                for word in words:
                    if len(word) > 2 and (any(c.isdigit() for c in word) or re.search('[a-zA-Z]', word)):
                        keywords.add(word.lower())
            
            st.divider()
            st.subheader("Результаты анализа")
            
            col1, col2 = st.columns(2)
            col1.metric("Медианная цена эталона", f"{median_ref_price:.0f} ₽")
            col2.metric("Ключевые слова для поиска", ", ".join(list(keywords)[:4]) + ("..." if len(keywords) > 4 else ""))
            
            exclude_words = [
                "чехол", "фильтр", "мешок", "щетка", "насадка", "аксессуар", 
                "запчаст", "аналог", "совместим", "копия", "подставка", 
                "крепление", "коврик", "тряпка", "расходник", "щетк"
            ]
            
            selected_urls = [s.url for s in selected_items]
            anomalies_found = False
            
            for item in st.session_state.search_results:
                name_lower = item.name.lower()
                
                if item.url in selected_urls: continue
                if any(word in name_lower for word in exclude_words): continue
                if keywords and not any(kw in name_lower for kw in keywords): continue
                    
                if item.price_rub < (median_ref_price * 0.65):
                    anomalies_found = True
                    discount = 100 - (item.price_rub / median_ref_price * 100)
                    
                    with st.container(border=True):
                        st.error(f"🔴 **Аномалия! Скидка {discount:.0f}%**")
                        st.markdown(f"**{item.name}**")
                        c1, c2 = st.columns([1, 2])
                        with c1:
                            st.metric("Цена", f"{item.price_rub:.0f} ₽", f"-{discount:.0f}% от эталона")
                        with c2:
                            st.link_button("Перейти к товару", item.url, type="primary")
            
            if not anomalies_found:
                st.success("✅ Аномалий не найдено. Все остальные товары стоят адекватно.")