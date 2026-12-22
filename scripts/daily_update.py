#!/usr/bin/env python3
"""
HK AO / JRE 每日備考資料庫自動更新腳本 (v2 升級版)
功能：
1. 抓取香港特區政府新聞公報 (info.gov.hk) 及香港電台 (RTHK) 港聞 RSS（含具體原文連結）
2. 讀取 data/index.json 過去 7 日已收錄議題，避免重複
3. 呼叫 Google Gemini API (gemini-3.5-flash-lite) 生成當日完整備考 JSON：
   - 每日政策熱點（強制使用新聞原文直達連結）
   - JRE 雙語實戰題（含詳細作答框架 Elaboration + 高分示範段落 Sample）
   - 雙語公文詞彙（自動去重累積至 vocab_master.json）
   - 面試情境題（含高分要點 + 作答框架 Elaboration + 示範回應 Sample）
4. 寫入 data/days/YYYY-MM-DD.json，並更新 data/index.json 及 data/vocab_master.json
"""

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

import feedparser
from google import genai
from google.genai import types

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DAYS_DIR = DATA_DIR / "days"
INDEX_FILE = DATA_DIR / "index.json"
VOCAB_FILE = DATA_DIR / "vocab_master.json"

RSS_FEEDS = [
    ("香港政府新聞公報", "https://www.info.gov.hk/gia/rss/general_zh.xml"),
    ("香港電台港聞", "https://rthk.hk/rthk/news/rss/c_expressnews_clocal.xml"),
]

ALLOWED_CATEGORIES = [
    "土地與基建",
    "財政與經濟",
    "醫療與民生",
    "創科與數碼",
    "綠色與交通",
    "管治與法治",
]


def get_hkt_today() -> str:
    hkt = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(hkt).strftime("%Y-%m-%d")


def format_zh_date(date_str: str) -> str:
    dt = datetime.datetime.strptime(date_str, "%Y-%m-%d")
    return f"{dt.year}年{dt.month}月{dt.day}日"


def fetch_rss_news(max_per_feed: int = 25) -> list[dict]:
    items = []
    for source_name, url in RSS_FEEDS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:max_per_feed]:
                title = (entry.get("title") or "").strip()
                link = (entry.get("link") or "").strip()
                summary = (entry.get("summary") or entry.get("description") or "").strip()
                summary = summary.replace("<p>", "").replace("</p>", " ").replace("<br/>", " ").strip()
                if title and link:
                    items.append({
                        "source": source_name,
                        "title": title,
                        "url": link,
                        "summary": summary[:250],
                    })
        except Exception as e:
            print(f"[警告] 讀取 RSS 失敗 ({source_name}): {e}", file=sys.stderr)
    return items


def load_recent_titles(days: int = 7) -> list[str]:
    if not INDEX_FILE.exists():
        return []
    data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    titles = []
    for entry in data.get("dates", [])[:days]:
        for t in entry.get("topics", []):
            titles.append(f"[{entry['date']}] {t['title']}")
    return titles


def build_prompt(date_str: str, zh_date: str, news_items: list[dict], recent_titles: list[str]) -> str:
    news_text = "\n".join(
        f"- [{n['source']}] {n['title']} | 原文URL: {n['url']} | 摘要: {n['summary']}"
        for n in news_items[:45]
    )
    recent_text = "\n".join(f"- {t}" for t in recent_titles) if recent_titles else "（暫無）"
    compact_date = date_str.replace("-", "")

    return f"""你是香港特別行政區政務主任（AO）及聯合招聘考試（JRE）的頂尖政策分析導師。
今天是 {zh_date}（{date_str}）。

【今日香港真實新聞與政府新聞公報素材】：
{news_text}

【過去 7 日已收錄的議題（請避免重複，除非有重大新進展）】：
{recent_text}

請從以上素材中，篩選出 **3 個最具政策深度、公共行政價值或社會爭議的香港政治／政策熱門議題**（排除純娛樂、純交通意外或個別罪案），並嚴格按照以下 JSON 格式輸出完整備考資料。

【嚴格要求】：
1. 全部中文內容必須使用**香港繁體中文及特區政府公文用語**。
2. `category` 必須從以下 6 個分類中選一：{", ".join(ALLOWED_CATEGORIES)}。
3. **參考資料連結（極重要）**：每個議題的 `references` 必須有 **3 項**，**必須優先直接使用上方素材提供的具體原文 URL（例如 `info.gov.hk/gia/general/...` 或 `news.rthk.hk/...`）**，讓用戶一按即直達新聞或政府新聞公報原文！只有在素材不足 3 條相關新聞時，才可補上真實政策局／立法會主頁，切勿編造不存在的深層網址。
4. `analysis_frameworks` 必須包含 4 大框架（`dimensions`、`stakeholders` 至少 4 個角色、`timeline_tradeoffs`、`mechanism_context`）及 `three_step_flow`。
5. `jreQuestions` 必須包含 **2 題**（1 題 `EN` 英文申論 + 1 題 `ZH` 中文申論），緊扣今日議題：
   - `framework` 必須包含 3 至 4 個詳盡的結構化要點（每點包含「論點 + 具體展開/機制分析」）。
   - `sampleParagraph` 必須提供一段 120-180 字（或英文 100-150 words）的**高分示範段落（Sample Answer Excerpt）**，展示 AO 公文語氣與論證邏輯。
6. `vocab` 必須包含 **5 至 6 個**今日議題涉及的標準雙語公文詞彙，並準確填寫 `category`。
7. `interviews` 必須包含 **2 題**（1 題「小組討論」+ 1 題「個人面試 / 情境題」）：
   - 除了 `tips`（高分回應要點）外，必須同時提供 `framework`（3 個結構化作答框架與詳細展開 Elaboration）及 `sampleAnswer`（一段 120-180 字的**高分面試示範回應 Sample**）。

請直接輸出純 JSON（不要加 markdown code fence），結構如下：
{{
  "label": "{zh_date}",
  "topics": [
    {{
      "id": "t-{compact_date}-1",
      "category": "土地與基建",
      "title": "議題標題",
      "summary": "100-150字核心背景與政策爭議摘要",
      "keyPoints": ["關鍵字1", "關鍵字2", "關鍵字3"],
      "references": [
        {{
          "title": "新聞或政府公報原文標題",
          "source": "香港政府新聞公報 / 香港電台",
          "summary": "重點說明",
          "url": "https://...（直接複製上方素材的原文 URL）"
        }}
      ],
      "analysis_frameworks": {{
        "dimensions": {{
          "governance": "...",
          "economic": "...",
          "social": "...",
          "env_culture": "..."
        }},
        "stakeholders": [
          {{"role": "政府", "interest": "...", "constraint": "..."}},
          {{"role": "企業／業界", "interest": "...", "constraint": "..."}},
          {{"role": "市民／受影響群體", "interest": "...", "constraint": "..."}},
          {{"role": "學界／監察機構", "interest": "...", "constraint": "..."}}
        ],
        "timeline_tradeoffs": {{
          "short_term": "...",
          "medium_term": "...",
          "long_term": "...",
          "criteria_and_tradeoff": "..."
        }},
        "mechanism_context": {{
          "structure_5w2h": "...",
          "comparison": "..."
        }},
        "three_step_flow": {{
          "step1_focus": "...",
          "step2_angles": "...",
          "step3_loop": "..."
        }}
      }}
    }}
  ],
  "jreQuestions": [
    {{
      "id": "jre-{compact_date}-1",
      "lang": "EN",
      "title": "English Title",
      "prompt": "Detailed JRE essay prompt...",
      "framework": [
        "1. [Core Argument] Detailed elaboration with policy mechanism and concrete examples...",
        "2. [Trade-off & Stakeholders] Detailed elaboration...",
        "3. [Actionable Recommendations] Phased implementation and KPIs..."
      ],
      "sampleParagraph": "A polished 100-150 word model paragraph demonstrating formal AO policy-memo tone and analytical closure..."
    }},
    {{
      "id": "jre-{compact_date}-2",
      "lang": "ZH",
      "title": "中文題目",
      "prompt": "詳細中文申論題...",
      "framework": [
        "1. 【審題與核心立場】詳細展開說明政策背景與目標...",
        "2. 【持份者與利弊權衡】具體分析各方阻力與取捨機制...",
        "3. 【分階段落地建議】提出短中長期可執行方案與量化指標..."
      ],
      "sampleParagraph": "一段約 150 字的高分中文公文示範段落，展示嚴謹邏輯、公文用語與具體論證..."
    }}
  ],
  "vocab": [
    {{
      "category": "土地與基建",
      "zh": "中文詞彙",
      "en": "English Official Term",
      "note": "簡短公文用法說明"
    }}
  ],
  "interviews": [
    {{
      "type": "小組討論",
      "title": "題目標題",
      "question": "情境描述與提問",
      "tips": ["高分回應要點 1", "高分回應要點 2"],
      "framework": [
        "1. 【破題定調】如何先釐清討論準則...",
        "2. 【多方權衡】如何兼顧財政、民生與執行可行性...",
        "3. 【折衷落地】如何提出具體且可操作的共識方案..."
      ],
      "sampleAnswer": "一段約 150 字的高分面試口語示範回應，展示冷靜、結構清晰且具政務主任思維的表達方式..."
    }},
    {{
      "type": "個人面試 / 情境題",
      "title": "題目標題",
      "question": "情境描述與提問",
      "tips": ["高分回應要點 1", "高分回應要點 2"],
      "framework": [
        "1. 【即時應變】如何穩定公眾/持份者情緒...",
        "2. 【根因排查】如何跨部門協調與檢視制度漏洞...",
        "3. 【長遠防範】如何建立監測機制與向公眾交代..."
      ],
      "sampleAnswer": "一段約 150 字的高分個人面試示範回應..."
    }}
  ]
}}
"""


def generate_daily_data(date_str: str, news_items: list[dict], recent_titles: list[str]) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("找不到環境變數 GEMINI_API_KEY，請先在 GitHub Secrets 設定。")

    client = genai.Client(api_key=api_key)
    prompt = build_prompt(date_str, format_zh_date(date_str), news_items, recent_titles)

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.4,
        ),
    )

    raw_text = response.text.strip()
    data = json.loads(raw_text)

    assert "topics" in data and len(data["topics"]) >= 1, "AI 回傳缺少 topics"
    data["label"] = data.get("label") or format_zh_date(date_str)
    return data


def update_index(date_str: str, day_data: dict):
    if INDEX_FILE.exists():
        index_data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    else:
        index_data = {"updatedAt": date_str, "dates": []}

    new_entry = {
        "date": date_str,
        "label": day_data.get("label", format_zh_date(date_str)),
        "topics": [
            {
                "id": t["id"],
                "category": t["category"],
                "title": t["title"],
                "keyPoints": t.get("keyPoints", []),
            }
            for t in day_data.get("topics", [])
        ],
    }

    dates = [d for d in index_data.get("dates", []) if d["date"] != date_str]
    dates.append(new_entry)
    dates.sort(key=lambda x: x["date"], reverse=True)

    index_data["updatedAt"] = dates[0]["date"]
    index_data["dates"] = dates
    INDEX_FILE.write_text(json.dumps(index_data, ensure_ascii=False, indent=2), encoding="utf-8")


def update_vocab_master(date_str: str, day_data: dict):
    if VOCAB_FILE.exists():
        vocab_data = json.loads(VOCAB_FILE.read_text(encoding="utf-8"))
    else:
        vocab_data = {"updatedAt": date_str, "items": []}

    vocab_map = {item["zh"].strip().lower(): item for item in vocab_data.get("items", [])}

    for v in day_data.get("vocab", []):
        zh = v.get("zh", "").strip()
        en = v.get("en", "").strip()
        if not zh or not en:
            continue
        key = zh.lower()
        if key not in vocab_map:
            vocab_map[key] = {
                "category": v.get("category", "綜合政策"),
                "zh": zh,
                "en": en,
                "note": v.get("note", "").strip(),
                "firstSeen": date_str,
                "lastSeen": date_str,
                "count": 1,
            }
        else:
            existing = vocab_map[key]
            if existing.get("lastSeen") != date_str:
                existing["count"] = existing.get("count", 1) + 1
                existing["lastSeen"] = date_str
            if not existing.get("note") and v.get("note"):
                existing["note"] = v["note"].strip()

    items = sorted(vocab_map.values(), key=lambda x: (x.get("lastSeen", ""), x.get("count", 1)), reverse=True)
    vocab_data["updatedAt"] = date_str
    vocab_data["items"] = items
    VOCAB_FILE.write_text(json.dumps(vocab_data, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="每日自動更新 HK AO/JRE 備考資料庫")
    parser.add_argument("--date", default=get_hkt_today(), help="指定日期 YYYY-MM-DD（預設香港今日）")
    args = parser.parse_args()
    target_date = args.date.strip()

    print(f"[1/4] 開始抓取 {target_date} 香港官方新聞與港聞 RSS...")
    news_items = fetch_rss_news()
    print(f"      共抓取 {len(news_items)} 則新聞素材。")
    if not news_items:
        raise RuntimeError("無法抓取任何 RSS 新聞，請稍後再試。")

    print("[2/4] 讀取過去 7 日議題以進行去重...")
    recent_titles = load_recent_titles(7)

    print("[3/4] 呼叫 Gemini AI 生成五大板塊備考內容...")
    day_data = generate_daily_data(target_date, news_items, recent_titles)

    print("[4/4] 寫入每日 JSON、更新總目錄及雙語詞彙總匯...")
    DAYS_DIR.mkdir(parents=True, exist_ok=True)
    day_file = DAYS_DIR / f"{target_date}.json"
    day_file.write_text(json.dumps(day_data, ensure_ascii=False, indent=2), encoding="utf-8")
    update_index(target_date, day_data)
    update_vocab_master(target_date, day_data)

    print(f"[完成] 已成功更新 {target_date}（共 {len(day_data['topics'])} 個議題、{len(day_data.get('vocab', []))} 個詞彙）。")


if __name__ == "__main__":
    main()
