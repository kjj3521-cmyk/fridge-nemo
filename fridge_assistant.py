import asyncio
import base64
import datetime
import json
import os
import urllib.error
import urllib.request
import edge_tts
from google import genai
from google.genai import types
import streamlit as st
import streamlit.components.v1 as components

# 1. API 키 및 GitHub 영구 저장소 설정 (Secrets 전용)
API_KEY = st.secrets.get("GEMINI_API_KEY", "")
GITHUB_TOKEN = st.secrets.get("GITHUB_TOKEN", "")
GITHUB_REPO = "kjj3521-cmyk/fridge-nemo"
DB_FILE = "fridge_db.json"

client = genai.Client(api_key=API_KEY) if API_KEY else None


# 자연스러운 한국어 여성 신경망 TTS (ko-KR-SunHiNeural)
async def _edge_tts_async(
    text: str, voice: str, rate: str, pitch: str
) -> bytes:
  communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
  audio_data = bytearray()
  async for chunk in communicate.stream():
    if chunk["type"] == "audio":
      audio_data.extend(chunk["data"])
  return bytes(audio_data)


@st.cache_data(show_spinner=False)
def generate_natural_mp3_b64(
    text: str,
    voice: str = "ko-KR-SunHiNeural",
    rate: str = "+4%",
    pitch: str = "+0Hz",
) -> str:
  if not text:
    return ""
  clean = (
      text.replace("*", "")
      .replace("#", "")
      .replace("`", "")
      .replace("\n", " ")
      .strip()
  )
  if not clean:
    return ""
  try:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    mp3_bytes = loop.run_until_complete(
        _edge_tts_async(clean, voice, rate, pitch)
    )
    loop.close()
    return base64.b64encode(mp3_bytes).decode("utf-8")
  except Exception:
    return ""


AK_AUDIO_B64 = generate_natural_mp3_b64(
    "악!", voice="ko-KR-SunHiNeural", rate="+15%", pitch="+12Hz"
)


# 2. GitHub 영구 동기화 기반 냉장고 데이터 로드 및 저장 함수
def _github_api_request(method: str, payload: dict = None):
  if not GITHUB_TOKEN:
    return None
  url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{DB_FILE}"
  headers = {
      "Authorization": f"Bearer {GITHUB_TOKEN}",
      "Accept": "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
  }
  data = json.dumps(payload).encode("utf-8") if payload else None
  req = urllib.request.Request(url, data=data, headers=headers, method=method)
  try:
    with urllib.request.urlopen(req, timeout=8) as resp:
      return json.loads(resp.read().decode("utf-8"))
  except Exception:
    return None


def load_db():
  if GITHUB_TOKEN:
    res = _github_api_request("GET")
    if res and "content" in res:
      st.session_state._gh_db_sha = res["sha"]
      decoded = base64.b64decode(res["content"]).decode("utf-8")
      data = json.loads(decoded)
      with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
      return data

  if not os.path.exists(DB_FILE):
    default_data = {
        "seasonings": [
            "진간장",
            "고춧가루",
            "다진마늘(냉동)",
            "굴소스",
            "참기름",
            "식용유",
            "설탕",
            "소금",
            "후추",
        ],
        "ingredients": {"양파": "2개 (12/05 등록)", "김치": "넉넉함"},
    }
    save_db(default_data)
    return default_data
  with open(DB_FILE, "r", encoding="utf-8") as f:
    return json.load(f)


def save_db(data):
  json_str = json.dumps(data, ensure_ascii=False, indent=2)
  with open(DB_FILE, "w", encoding="utf-8") as f:
    f.write(json_str)

  if GITHUB_TOKEN:
    sha = st.session_state.get("_gh_db_sha")
    if not sha:
      existing = _github_api_request("GET")
      if existing and "sha" in existing:
        sha = existing["sha"]

    payload = {
        "message": (
            "Update fridge inventory"
            f" ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M')})"
        ),
        "content": base64.b64encode(json_str.encode("utf-8")).decode("utf-8"),
    }
    if sha:
      payload["sha"] = sha

    res = _github_api_request("PUT", payload)
    if res and "content" in res:
      st.session_state._gh_db_sha = res["content"]["sha"]


# 3. AI가 호출할 도구(Function Calling) 정의
def add_or_update_ingredient(name: str, amount_or_status: str = "적당량") -> str:
  """냉장고에 새로운 식재료를 추가하거나, 기존 식재료의 수량/상태(예: 냉동, 반 남음)를 수정합니다."""
  db = load_db()
  today = datetime.datetime.now().strftime("%m/%d")
  db["ingredients"][name] = f"{amount_or_status} ({today} 기준)"
  save_db(db)
  return f"냉장고에 '{name}'({amount_or_status}) 항목을 업데이트했습니다."


def remove_ingredient(name: str) -> str:
  """다 쓰거나 버린 식재료를 냉장고 목록에서 삭제합니다."""
  db = load_db()
  if name in db["ingredients"]:
    del db["ingredients"][name]
    save_db(db)
    return f"냉장고에서 '{name}' 항목을 삭제했습니다."
  return f"냉장고 목록에 '{name}' 항목이 없습니다."


def modify_seasonings(
    add_list: list[str] = None, remove_list: list[str] = None
) -> str:
  """기본 조미료 목록에 여러 조미료를 한 번에 추가하거나 삭제, 또는 상태가 포함된 이름(예: '다진마늘(냉동)')으로 교체합니다."""
  db = load_db()
  if remove_list:
    db["seasonings"] = [
        s
        for s in db["seasonings"]
        if not any(rem in s for rem in remove_list)
    ]
  if add_list:
    for item in add_list:
      if item not in db["seasonings"]:
        db["seasonings"].append(item)
  save_db(db)
  return f"기본 조미료 목록이 업데이트되었습니다: {', '.join(db['seasonings'])}"


def open_inventory_hud(target: str = "all") -> str:
  """사용자가 냉장고에 있는 식재료나 기본 조미료 목록을 보여달라고 요청할 때 화면에 팝업 창을 띄웁니다."""
  st.session_state.show_hud_modal = True
  return "냉장고 식재료와 조미료 현황 창을 화면에 띄웠습니다."


def close_inventory_hud() -> str:
  """열려 있는 냉장고 재료 및 조미료 팝업 창을 닫습니다."""
  st.session_state.show_hud_modal = False
  return "냉장고 현황 창을 닫았습니다."


# 4. Gemini 처리 함수 (안정적인 모델명 및 명확한 오류 진단 포함)
def process_nimo_request(
    user_text: str = None, audio_b64: str = None, mime_type: str = "audio/mp4"
):
  if not client:
    err = (
        "⚠️ **GEMINI_API_KEY**가 설정되지 않았습니다. Streamlit Cloud의 Settings ->"
        " Secrets에 새 API 키를 입력해 주세요."
    )
    return (
        "(설정 오류)",
        err,
        generate_natural_mp3_b64("제미나이 API 키가 설정되지 않았어요."),
    )

  current_db = load_db()
  clean_mime = mime_type.split(";")[0].strip() if mime_type else "audio/mp4"

  heard_transcript = user_text
  if audio_b64:
    audio_bytes = base64.b64decode(audio_b64)
    try:
      stt_res = client.models.generate_content(
          model="gemini-2.5-flash",
          contents=[
              types.Part.from_bytes(data=audio_bytes, mime_type=clean_mime),
              (
                  "이 오디오에서 사용자가 말한 한국어 문장만 정확히 텍스트로 받아적으세요. 설명이나 따옴표 없이 들린 말만"
                  " 출력하고, 아무 말도 없으면 'NONE'이라고만 출력하세요."
              ),
          ],
          config=types.GenerateContentConfig(temperature=0.0),
      )
      heard_transcript = (stt_res.text or "").strip()
    except Exception as e:
      err = (
          f"⚠️ **음성 인식 API 오류:** `{str(e)}`\n\n(API 키가 만료되었거나 차단되었을 수 있습니다. Google AI"
          " Studio에서 새 키를 발급받아 Streamlit Secrets에 업데이트해 주세요.)"
      )
      return (
          "(음성 인식 오류)",
          err,
          generate_natural_mp3_b64(
              "음성 인식 중 오류가 발생했어요. API 키를 확인해 주세요."
          ),
      )

    if not heard_transcript or heard_transcript == "NONE":
      msg = "말씀이 잘 들리지 않았어요. '니모'라고 부르신 뒤 다시 말씀해 주세요."
      return (
          "(무음)",
          msg,
          generate_natural_mp3_b64(
              "잘 들리지 않았어요. 다시 한 번 말씀해 주세요."
          ),
      )

  system_instruction = f"""
    당신은 우리 집 주방을 책임지는 친절하고 센스 있는 전담 요리사 AI 비서 '니모'입니다.
    [현재 냉장고 재료]: {json.dumps(current_db['ingredients'], ensure_ascii=False)}
    [우리집 기본 조미료]: {', '.join(current_db['seasonings'])}
    [현재 냉장고 창 열림 여부]: {st.session_state.get('show_hud_modal', False)}
    
    [말투 및 성격 규칙 - 매우 중요]:
    - 군대 용어나 해병대 말투('악!', '필승', '~습니따', '보급창고', '전개', '철수' 등)는 절대 사용하지 마세요!
    - 다정하고 프로페셔널한 일반 셰프(요리사)처럼 자연스럽고 부드러운 해요체로 대답하세요.

    [기능 규칙]:
    1. 사용자의 질문 의도에 정확히 대답하세요.
    2. 재료를 추가/삭제/수정해 달라는 요청일 때는 해당 도구 함수를 호출해 DB를 수정하세요.
    3. 사용자가 "냉장고에 뭐 있어?", "재료 보여줘", "조미료 뭐 있지?" 등 목록을 물어보면 `open_inventory_hud` 도구를 호출하세요.
    4. 사용자가 "창 닫아줘", "닫아", "치워줘", "화면 꺼줘", "이제 됐어" 등 창을 닫으라는 요청을 하면 반드시 `close_inventory_hud` 도구를 호출해 창을 닫으세요!
    5. [출력 형식 규칙]:
       반드시 답변을 두 부분으로 나누어 작성하고, 중간에 구분자 `|||TTS|||` 를 넣으세요.
       - **`|||TTS|||` 앞부분 (화면 출력용):** 요리사답게 자세하고 친절하게 작성하세요.
       - **`|||TTS|||` 뒷부분 (음성 출력용):** 여성 성우의 목소리로 자연스럽게 읽어줄 부분이므로 **줄바꿈이나 특수기호 없이, 구어체로 자연스럽게 이어지는 1~2문장**으로 요약하세요.
    """

  history_context = ""
  if "messages" in st.session_state and len(st.session_state.messages) > 1:
    recent = st.session_state.messages[-4:]
    history_context = (
        "\n[최근 대화 맥락]:\n"
        + "\n".join([f"{m['role']}: {m['content']}" for m in recent])
        + "\n"
    )

  try:
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=f"{history_context}\n사용자 질문: {heard_transcript}",
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[
                add_or_update_ingredient,
                remove_ingredient,
                modify_seasonings,
                open_inventory_hud,
                close_inventory_hud,
            ],
            temperature=0.4,
        ),
    )
  except Exception as e:
    err = f"⚠️ **AI 응답 오류:** `{str(e)}`"
    return (
        heard_transcript,
        err,
        generate_natural_mp3_b64("답변을 생성하는 중 오류가 발생했어요."),
    )

  raw_text = (response.text or "").strip()
  if "|||TTS|||" in raw_text:
    display_text, tts_text = raw_text.split("|||TTS|||", 1)
    display_text = display_text.strip()
    tts_text = tts_text.strip()
  else:
    display_text = raw_text
    tts_text = (
        "요청하신 내용을 화면에 정리해 드렸어요."
        if len(raw_text) > 50
        else raw_text
    )

  mp3_b64 = generate_natural_mp3_b64(
      tts_text, voice="ko-KR-SunHiNeural", rate="+4%", pitch="+0Hz"
  )
  return heard_transcript, display_text, mp3_b64


# 5. Streamlit 페이지 설정 및 3D 홀로그램 콕핏 CSS
st.set_page_config(page_title="NEMO // 3D KITCHEN HUD", page_icon="🍳", layout="wide")

if "last_audio_b64" not in st.session_state:
  st.session_state.last_audio_b64 = ""
if "show_hud_modal" not in st.session_state:
  st.session_state.show_hud_modal = False
if "messages" not in st.session_state:
  st.session_state.messages = [{
      "role": "assistant",
      "content": (
          "**[NEMO ONLINE]** 안녕하세요! 우리 집 전담 요리사 **니모**입니다. 상단 코어를 눌러 활성화한 뒤 **'니모'**라고 부르시면 **'악!'** 하고 대답할게요."
      ),
  }]

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;900&family=Noto+Sans+KR:wght@300;400;600;700&display=swap');

.stApp {
    background: 
        radial-gradient(circle at 50% 42%, rgba(0, 243, 255, 0.09) 0%, rgba(4, 11, 20, 0.96) 65%),
        linear-gradient(180deg, #02060d 0%, #061322 50%, #030912 100%);
    color: #e0f7fa;
    font-family: 'Noto Sans KR', sans-serif;
    overflow-x: hidden;
}

.stApp::before {
    content: "";
    position: fixed;
    inset: 0;
    background-image: 
        linear-gradient(rgba(0, 243, 255, 0.06) 1px, transparent 1px),
        linear-gradient(90deg, rgba(0, 243, 255, 0.06) 1px, transparent 1px);
    background-size: 45px 45px;
    transform: perspective(600px) rotateX(28deg) scale(1.3);
    transform-origin: center top;
    pointer-events: none;
    z-index: 0;
}

header[data-testid="stHeader"] { display: none !important; }
.block-container {
    padding-top: 136px !important;
    padding-bottom: 5.5rem !important;
    max-width: 1150px !important;
    position: relative;
    z-index: 1;
}

iframe[title="streamlit.components.v1.html"] {
    position: fixed !important;
    top: 10px !important;
    left: 50% !important;
    transform: translateX(-50%) !important;
    width: calc(100% - 32px) !important;
    max-width: 1120px !important;
    z-index: 9995 !important;
    border-radius: 16px !important;
    backdrop-filter: blur(14px) !important;
    -webkit-backdrop-filter: blur(14px) !important;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.65) !important;
}

@keyframes holoFadeIn {
    0% { opacity: 0; transform: perspective(1000px) rotateX(8deg) scale(0.94) translateY(15px); }
    100% { opacity: 1; transform: perspective(1000px) rotateX(0deg) scale(1) translateY(0); }
}

.holo-overlay {
    position: fixed;
    inset: 0;
    background: rgba(2, 8, 18, 0.84);
    backdrop-filter: blur(8px);
    z-index: 9996;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 130px 20px 20px 20px;
}

.holo-modal-window {
    width: 100%;
    max-width: 860px;
    max-height: 74vh;
    overflow-y: auto;
    background: linear-gradient(135deg, rgba(8, 30, 50, 0.96) 0%, rgba(4, 15, 28, 0.99) 100%);
    border: 1.5px solid #00f3ff;
    box-shadow: 0 0 40px rgba(0, 243, 255, 0.35), inset 0 0 25px rgba(0, 243, 255, 0.12);
    border-radius: 18px;
    padding: 24px 28px;
    animation: holoFadeIn 0.35s cubic-bezier(0.16, 1, 0.3, 1) forwards;
    position: relative;
}

.hud-title {
    font-family: 'Orbitron', 'Noto Sans KR', sans-serif;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 2px;
    color: #00f3ff;
    text-shadow: 0 0 10px rgba(0, 243, 255, 0.7);
    border-bottom: 1px solid rgba(0, 243, 255, 0.3);
    padding-bottom: 10px;
    margin-bottom: 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
}
.hud-badge-orange {
    background: rgba(255, 140, 0, 0.18);
    border: 1px solid #ff8c00;
    color: #ffb74d;
    font-size: 11px;
    padding: 3px 9px;
    border-radius: 4px;
    font-family: 'Orbitron', sans-serif;
}

.ing-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 12px;
    margin-bottom: 22px;
}
.ing-item {
    background: rgba(0, 243, 255, 0.08);
    border-left: 3px solid #00f3ff;
    border-right: 1px solid rgba(0, 243, 255, 0.25);
    padding: 11px 14px;
    border-radius: 0 10px 10px 0;
}
.ing-name {
    font-weight: 700;
    color: #ffffff;
    font-size: 15px;
    text-shadow: 0 0 6px rgba(0, 243, 255, 0.4);
}
.ing-info {
    font-size: 12px;
    color: #7dd3fc;
    margin-top: 3px;
}
.ing-bar-bg {
    width: 100%;
    height: 4px;
    background: rgba(255, 255, 255, 0.1);
    margin-top: 7px;
    border-radius: 2px;
    overflow: hidden;
}
.ing-bar-fill {
    height: 100%;
    background: linear-gradient(90deg, #00f3ff, #ff8c00);
    box-shadow: 0 0 8px #00f3ff;
}

.hex-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin-top: 10px;
}
.hex-chip {
    background: linear-gradient(135deg, rgba(0, 243, 255, 0.18), rgba(255, 140, 0, 0.14));
    border: 1px solid rgba(0, 243, 255, 0.55);
    color: #e0f7fa;
    padding: 8px 15px;
    font-size: 13px;
    font-weight: 600;
    clip-path: polygon(8% 0%, 92% 0%, 100% 50%, 92% 100%, 8% 100%, 0% 50%);
    text-shadow: 0 0 5px rgba(0, 243, 255, 0.5);
}

.briefing-header {
    background: linear-gradient(90deg, rgba(8, 28, 46, 0.78), rgba(4, 15, 28, 0.85));
    border: 1px solid rgba(0, 243, 255, 0.4);
    border-radius: 12px;
    padding: 12px 18px;
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
}

div[data-testid="stChatMessage"] {
    background: rgba(6, 22, 38, 0.82) !important;
    border: 1px solid rgba(0, 243, 255, 0.35) !important;
    border-radius: 14px !important;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.45), inset 0 0 12px rgba(0, 243, 255, 0.06) !important;
    padding: 14px 18px !important;
    margin-bottom: 12px !important;
}
div[data-testid="stChatMessage"] p, div[data-testid="stChatMessage"] li {
    color: #e2f1f8 !important;
    line-height: 1.68 !important;
}
div[data-testid="stChatMessage"] strong {
    color: #00f3ff !important;
}

div[data-testid="stChatInput"] {
    background: rgba(4, 16, 28, 0.94) !important;
    border: 1px solid #00f3ff !important;
    border-radius: 12px !important;
    box-shadow: 0 0 18px rgba(0, 243, 255, 0.25) !important;
    z-index: 9999 !important;
}
div[data-testid="stChatInput"] textarea { color: #ffffff !important; }

div.stButton > button {
    background: linear-gradient(90deg, rgba(0, 243, 255, 0.22), rgba(0, 150, 255, 0.32)) !important;
    border: 1px solid #00f3ff !important;
    color: #e0f7fa !important;
    font-family: 'Orbitron', 'Noto Sans KR', sans-serif !important;
    font-size: 12px !important;
    font-weight: 700 !important;
    border-radius: 8px !important;
    box-shadow: 0 0 12px rgba(0, 243, 255, 0.25) !important;
    position: relative;
    z-index: 9998 !important;
}
div.stButton > button:hover {
    background: rgba(0, 243, 255, 0.38) !important;
    box-shadow: 0 0 18px rgba(0, 243, 255, 0.6) !important;
}
</style>
""",
    unsafe_allow_html=True,
)

# 6. 채팅창 브릿지 또는 직접 입력 처리
if prompt := st.chat_input(
    "니모에게 요리나 냉장고 관리를 부탁해 보세요 ('냉장고 재료 보여줘' / '창 닫아줘')..."
):
  if prompt.startswith("__AUDIO__:"):
    _, mime_type, b64_data = prompt.split(":", 2)
    heard_text, display_reply, mp3_reply = process_nimo_request(
        audio_b64=b64_data, mime_type=mime_type
    )
    st.session_state.messages.append(
        {"role": "user", "content": f"🎙️ **[음성]** {heard_text}"}
    )
    st.session_state.messages.append(
        {"role": "assistant", "content": display_reply}
    )
    st.session_state.last_audio_b64 = mp3_reply
    st.rerun()
  else:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
      st.markdown(prompt)

    _, display_reply, mp3_reply = process_nimo_request(user_text=prompt)
    st.session_state.messages.append(
        {"role": "assistant", "content": display_reply}
    )
    st.session_state.last_audio_b64 = mp3_reply
    st.rerun()

# 7. 상단 고정 3D 회전 AI 코어 레이더 + Streamlit Cloud 호환 음성 엔진
cockpit_hud_html = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;900&family=Noto+Sans+KR:wght@400;700&display=swap');

body {{
    margin: 0;
    padding: 0;
    background: transparent;
    font-family: 'Orbitron', 'Noto Sans KR', sans-serif;
    color: #e0f7fa;
    overflow: hidden;
}}

.cockpit-top {{
    background: linear-gradient(90deg, rgba(6,24,42,0.92) 0%, rgba(10,36,60,0.96) 50%, rgba(6,24,42,0.92) 100%);
    border: 1px solid rgba(0, 243, 255, 0.6);
    box-shadow: 0 0 25px rgba(0, 243, 255, 0.25), inset 0 0 20px rgba(0, 243, 255, 0.12);
    border-radius: 16px;
    padding: 12px 22px;
    display: flex;
    align-items: center;
    justify-content: space-between;
}}

.sys-stats {{
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 185px;
}}
.sys-title {{
    font-size: 16px;
    font-weight: 900;
    letter-spacing: 2px;
    color: #00f3ff;
    text-shadow: 0 0 12px rgba(0, 243, 255, 0.8);
}}
.stat-row {{
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;
    color: #7dd3fc;
}}
.mini-bar {{
    width: 75px;
    height: 6px;
    background: rgba(255,255,255,0.1);
    border-radius: 3px;
    overflow: hidden;
}}
.mini-fill-cyan {{ width: 98%; height: 100%; background: #00f3ff; box-shadow: 0 0 8px #00f3ff; }}
.mini-fill-orange {{ width: 94%; height: 100%; background: #ff8c00; box-shadow: 0 0 8px #ff8c00; }}

.core-wrapper {{
    display: flex;
    align-items: center;
    gap: 16px;
}}
.radar-core {{
    width: 78px;
    height: 78px;
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
}}
.ring-outer {{
    position: absolute;
    inset: 0;
    border-radius: 50%;
    border: 2px dashed #00f3ff;
    box-shadow: 0 0 15px rgba(0, 243, 255, 0.5);
    animation: spinCW 12s linear infinite;
}}
.ring-mid {{
    position: absolute;
    inset: 9px;
    border-radius: 50%;
    border: 2px solid transparent;
    border-top-color: #ff8c00;
    border-bottom-color: #ff8c00;
    animation: spinCCW 6s linear infinite;
}}
.ring-inner {{
    position: absolute;
    inset: 18px;
    border-radius: 50%;
    border: 1.5px solid #00f3ff;
    background: radial-gradient(circle, rgba(0,243,255,0.28) 0%, transparent 75%);
    animation: pulseCore 2s ease-in-out infinite;
}}
.core-dot {{
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: #ff8c00;
    box-shadow: 0 0 12px #ff8c00;
    z-index: 2;
}}

.radar-core.listening .ring-outer {{ border-color: #00ff88; box-shadow: 0 0 22px #00ff88; animation-duration: 3s; }}
.radar-core.listening .ring-inner {{ border-color: #00ff88; background: radial-gradient(circle, rgba(0,255,136,0.45) 0%, transparent 75%); }}
.radar-core.listening .core-dot {{ background: #00ff88; box-shadow: 0 0 16px #00ff88; }}

@keyframes spinCW {{ 100% {{ transform: rotate(360deg); }} }}
@keyframes spinCCW {{ 100% {{ transform: rotate(-360deg); }} }}
@keyframes pulseCore {{
    0%, 100% {{ transform: scale(0.95); opacity: 0.8; }}
    50% {{ transform: scale(1.06); opacity: 1; }}
}}

.control-box {{ display: flex; flex-direction: column; gap: 6px; }}
.hud-btn-row {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
.btn-cyber {{
    background: linear-gradient(90deg, rgba(0, 243, 255, 0.2), rgba(0, 150, 255, 0.3));
    border: 1px solid #00f3ff;
    color: #ffffff;
    font-family: 'Orbitron', 'Noto Sans KR', sans-serif;
    font-size: 12px;
    font-weight: 700;
    padding: 7px 14px;
    border-radius: 6px;
    cursor: pointer;
    box-shadow: 0 0 12px rgba(0, 243, 255, 0.3);
}}
.btn-cyber.active {{
    background: rgba(255, 70, 70, 0.28);
    border-color: #ff5252;
    box-shadow: 0 0 15px rgba(255, 82, 82, 0.5);
}}
.btn-talk {{
    background: rgba(0, 255, 136, 0.18);
    border: 1px solid #00ff88;
    color: #a7f3d0;
    font-family: 'Orbitron', 'Noto Sans KR', sans-serif;
    font-size: 11px;
    font-weight: 700;
    padding: 7px 11px;
    border-radius: 6px;
    cursor: pointer;
}}
.status-readout {{ font-family: 'Noto Sans KR', sans-serif; font-size: 13px; color: #bae6fd; }}

.wave-box {{ display: flex; flex-direction: column; align-items: flex-end; gap: 4px; min-width: 185px; }}
#waveCanvas {{ border: 1px solid rgba(0, 243, 255, 0.35); background: rgba(0, 15, 30, 0.65); border-radius: 6px; }}
#heardText {{ font-family: 'Noto Sans KR', sans-serif; font-size: 12px; color: #ff8c00; max-width: 185px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
</style>

<div class="cockpit-top">
    <div class="sys-stats">
        <div class="sys-title">NEMO // CHEF HUD</div>
        <div class="stat-row">
            <span>CLOUD SYNC</span>
            <div class="mini-bar"><div class="mini-fill-cyan"></div></div>
            <span style="color:#00f3ff;">GIT-DB</span>
        </div>
        <div class="stat-row">
            <span>WAKE RADAR</span>
            <div class="mini-bar"><div class="mini-fill-orange"></div></div>
            <span style="color:#ff8c00;">ON</span>
        </div>
    </div>

    <div class="core-wrapper">
        <div id="radarCore" class="radar-core" onclick="toggleNimo()" title="클릭하여 니모 호출 대기 전환">
            <div class="ring-outer"></div>
            <div class="ring-mid"></div>
            <div class="ring-inner"></div>
            <div class="core-dot"></div>
        </div>
        <div class="control-box">
            <div class="hud-btn-row">
                <button id="siriBtn" class="btn-cyber" onclick="toggleNimo()">🎙️ ACTIVATE NEMO ('니모')</button>
                <button class="btn-talk" onclick="manualWakeTrigger()">⚡ 지금 바로 말하기</button>
            </div>
            <div id="siriStatus" class="status-readout">코어를 터치하면 <b>'니모'</b> 호출 대기 모드가 켜집니다.</div>
        </div>
    </div>

    <div class="wave-box">
        <canvas id="waveCanvas" width="175" height="42"></canvas>
        <div id="heardText">STANDBY // READY</div>
    </div>
</div>

<script>
// Streamlit Cloud의 이중 Iframe 구조에서도 안전하게 동일 출처 부모 창만 참조
function getAppWin() {{
    try {{
        if (window.parent && window.parent.document) return window.parent;
    }} catch (e) {{}}
    return window;
}}

const pWin = getAppWin();
const pDoc = pWin.document;
const WAKE_WORDS = ["니모", "네모", "이모", "리모", "미모", "니뭐", "니 모", "네 모", "이 모", "임오", "기모", "nemo", "nimo"];
const AK_B64 = "{AK_AUDIO_B64}";

const canvas = document.getElementById('waveCanvas');
const ctx2d = canvas.getContext('2d');
let currentAmp = 2;
let wavePhase = 0;

function drawOscilloscope() {{
    ctx2d.clearRect(0, 0, canvas.width, canvas.height);
    ctx2d.beginPath();
    ctx2d.strokeStyle = currentAmp > 8 ? '#00ff88' : '#00f3ff';
    ctx2d.lineWidth = 1.8;
    for (let x = 0; x < canvas.width; x++) {{
        const norm = x / canvas.width;
        const envelope = Math.sin(norm * Math.PI);
        const y = (canvas.height / 2) + Math.sin(x * 0.14 + wavePhase) * currentAmp * envelope;
        if (x === 0) ctx2d.moveTo(x, y);
        else ctx2d.lineTo(x, y);
    }}
    ctx2d.stroke();
    wavePhase += 0.18;
    currentAmp = Math.max(2, currentAmp * 0.92);
    requestAnimationFrame(drawOscilloscope);
}}
drawOscilloscope();

function isNimoOn() {{ return pWin.sessionStorage.getItem('nimo_siri_active') === 'true'; }}
function setNimoOn(val) {{ pWin.sessionStorage.setItem('nimo_siri_active', val ? 'true' : 'false'); }}

function updateUI(mode, text) {{
    const btn = document.getElementById('siriBtn');
    const stEl = document.getElementById('siriStatus');
    const core = document.getElementById('radarCore');
    if (!btn || !stEl || !core) return;

    core.classList.remove('listening');
    btn.classList.remove('active');

    if (mode === 'off') {{
        btn.innerText = "🎙️ ACTIVATE NEMO ('니모')";
        stEl.innerHTML = text || "코어를 터치하면 <b>'니모'</b> 호출 대기 모드가 켜집니다.";
    }} else if (mode === 'wake_wait') {{
        btn.innerText = "🔴 STANDBY (호출 대기 중)";
        btn.classList.add('active');
        stEl.innerHTML = text || "👂 <b>'니모'</b> 호출 대기 중... 부르면 '악!' 하고 대답합니다.";
    }} else if (mode === 'recording') {{
        btn.innerText = "🟢 RECEIVING VOICE...";
        core.classList.add('listening');
        stEl.innerHTML = text || "🟢 <b style='color:#00ff88;'>악! 말씀하세요 (종료 2.2초 후 전송)</b>";
    }}
}}

if (!pWin._nimoAudioPlayer) {{
    pWin._nimoAudioPlayer = new Audio();
}}

function playMp3B64(b64Data, onDone, playbackRate = 1.0) {{
    if (!b64Data) {{ if (onDone) onDone(); return; }}
    stopWakeWatcherOnly();
    pWin._nimoBusy = true;

    const player = pWin._nimoAudioPlayer;
    player.pause();
    player.src = "data:audio/mp3;base64," + b64Data;
    player.playbackRate = playbackRate;

    let doneCalled = false;
    const finish = () => {{
        if (doneCalled) return;
        doneCalled = true;
        clearTimeout(safetyTimer);
        pWin._nimoBusy = false;
        if (onDone) setTimeout(onDone, 150);
    }};

    const safetyTimer = setTimeout(finish, 12000);
    player.onended = finish;
    player.onerror = finish;

    player.play().catch(e => {{
        console.log("Audio play blocked:", e);
        finish();
    }});
}}

function stopWakeWatcherOnly() {{
    if (pWin._wakeRec) {{
        try {{
            pWin._wakeRec.onresult = null;
            pWin._wakeRec.onend = null;
            pWin._wakeRec.onerror = null;
            pWin._wakeRec.abort();
        }} catch(e) {{}}
        pWin._wakeRec = null;
    }}
}}

function releaseMicStream() {{
    if (pWin._sharedStream) {{
        try {{
            pWin._sharedStream.getTracks().forEach(t => t.stop());
        }} catch(e) {{}}
        pWin._sharedStream = null;
    }}
}}

pWin._nimoBusy = false;
stopWakeWatcherOnly();
releaseMicStream();

const pendingAudio = "{st.session_state.last_audio_b64}";
if (pendingAudio && pendingAudio.length > 0) {{
    updateUI('wake_wait', "🔊 <b>니모가 답변을 말하고 있습니다...</b>");
    playMp3B64(pendingAudio, () => {{
        if (isNimoOn()) startWakeWordWatcher();
    }}, 1.0);
}} else if (isNimoOn()) {{
    updateUI('wake_wait');
    setTimeout(() => startWakeWordWatcher(), 300);
}}

if (pWin._nimoWatchdog) clearInterval(pWin._nimoWatchdog);
pWin._nimoWatchdog = setInterval(() => {{
    if (isNimoOn() && !pWin._nimoBusy && !pWin._wakeRec) {{
        startWakeWordWatcher();
    }}
}}, 2000);

function submitAudioToChat(blob) {{
    const reader = new FileReader();
    reader.onloadend = () => {{
        const b64 = reader.result.split(',')[1];
        const mime = blob.type || 'audio/mp4';
        const payload = "__AUDIO__:" + mime + ":" + b64;
        const chatInput = pDoc.querySelector('textarea[data-testid="stChatInputTextArea"]');
        if (chatInput) {{
            const nativeSetter = Object.getOwnPropertyDescriptor(pWin.HTMLTextAreaElement.prototype, "value").set;
            nativeSetter.call(chatInput, payload);
            chatInput.dispatchEvent(new Event('input', {{ bubbles: true }}));
            setTimeout(() => {{
                const btn = pDoc.querySelector('button[data-testid="stChatInputSubmitButton"]');
                if (btn) btn.click();
            }}, 100);
        }} else {{
            updateUI('wake_wait', "❌ 채팅 입력창 연결 실패 - 새로고침 후 다시 시도해 주세요.");
            pWin._nimoBusy = false;
        }}
    }};
    reader.readAsDataURL(blob);
}}

async function recordUserCommand() {{
    if (!isNimoOn()) setNimoOn(true);
    pWin._nimoBusy = true;
    stopWakeWatcherOnly();
    updateUI('recording');

    try {{
        // 호출어 감지 종료 직후 마이크 스트림 새로 획득
        releaseMicStream();
        const stream = await navigator.mediaDevices.getUserMedia({{ audio: true }});
        pWin._sharedStream = stream;

        const AudioContext = pWin.AudioContext || pWin.webkitAudioContext;
        const audioCtx = new AudioContext();
        const source = audioCtx.createMediaStreamSource(stream);
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 512;
        source.connect(analyser);

        const recorder = new MediaRecorder(stream);
        const chunks = [];
        recorder.ondataavailable = e => {{ if (e.data.size > 0) chunks.push(e.data); }};
        recorder.onstop = () => {{
            audioCtx.close();
            // 녹음 종료 즉시 마이크 점유 해제 (다음 호출어 감지를 위해 필수)
            releaseMicStream();
            const blob = new Blob(chunks, {{ type: recorder.mimeType }});
            if (blob.size > 1200) {{
                updateUI('recording', "⏳ <b>니모가 음성을 분석하고 있습니다...</b>");
                submitAudioToChat(blob);
            }} else {{
                pWin._nimoBusy = false;
                if (isNimoOn()) startWakeWordWatcher();
            }}
        }};

        recorder.start();

        const dataArray = new Uint8Array(analyser.frequencyBinCount);
        let hasSpoken = false;
        let silenceStart = null;
        const startTime = Date.now();

        const checkTimer = setInterval(() => {{
            if (!isNimoOn()) {{
                clearInterval(checkTimer);
                if (recorder.state !== 'inactive') recorder.stop();
                return;
            }}

            analyser.getByteFrequencyData(dataArray);
            let sum = 0;
            for (let i = 0; i < dataArray.length; i++) sum += dataArray[i];
            const vol = Math.round(sum / dataArray.length);
            currentAmp = Math.max(currentAmp, vol * 0.8);

            if (vol > 9) {{
                hasSpoken = true;
                silenceStart = null;
            }} else if (hasSpoken) {{
                if (!silenceStart) silenceStart = Date.now();
                if (Date.now() - silenceStart > 2200) {{
                    clearInterval(checkTimer);
                    if (recorder.state !== 'inactive') recorder.stop();
                }}
            }} else if (Date.now() - startTime > 6500) {{
                clearInterval(checkTimer);
                if (recorder.state !== 'inactive') recorder.stop();
            }}
        }}, 100);

    }} catch (err) {{
        releaseMicStream();
        pWin._nimoBusy = false;
        updateUI('off', "❌ 마이크 권한 필요: Safari 주소창 'AA' -> 웹사이트 설정 -> 마이크 '허용'");
    }}
}}

function manualWakeTrigger() {{
    setNimoOn(true);
    pWin._nimoBusy = true;
    stopWakeWatcherOnly();
    const heardEl = document.getElementById('heardText');
    if (heardEl) heardEl.innerText = "MANUAL: '악!'";
    updateUI('recording', "🔊 <b style='color:#ff8c00;'>악!</b>");
    currentAmp = 18;
    playMp3B64(AK_B64, () => {{
        recordUserCommand();
    }}, 1.0);
}}

function startWakeWordWatcher() {{
    if (!isNimoOn() || pWin._nimoBusy) return;

    // iOS Safari에서는 getUserMedia 점유를 풀어야 SpeechRecognition이 작동함
    releaseMicStream();

    const SpeechRecognition = pWin.SpeechRecognition || pWin.webkitSpeechRecognition;
    if (!SpeechRecognition) {{
        updateUI('off', "❌ 이 브라우저는 호출어 감지를 지원하지 않습니다.");
        return;
    }}

    stopWakeWatcherOnly();

    const rec = new SpeechRecognition();
    pWin._wakeRec = rec;
    rec.lang = 'ko-KR';
    rec.continuous = true;
    rec.interimResults = true;

    updateUI('wake_wait');

    rec.onresult = (event) => {{
        if (!isNimoOn() || pWin._nimoBusy) return;
        for (let i = event.resultIndex; i < event.results.length; ++i) {{
            const text = event.results[i][0].transcript.trim();
            const heardEl = document.getElementById('heardText');
            if (heardEl) heardEl.innerText = "HEARD: " + text;
            currentAmp = 15;

            const lower = text.toLowerCase().replace(/\s+/g, "");
            if (WAKE_WORDS.some(w => lower.includes(w.replace(/\s+/g, "")))) {{
                pWin._nimoBusy = true;
                stopWakeWatcherOnly();
                if (heardEl) heardEl.innerText = "WAKE: '악!'";
                updateUI('recording', "🔊 <b style='color:#ff8c00;'>악!</b>");
                currentAmp = 20;
                playMp3B64(AK_B64, () => {{
                    recordUserCommand();
                }}, 1.0);
                return;
            }}
        }}
    }};

    rec.onend = () => {{
        pWin._wakeRec = null;
        if (isNimoOn() && !pWin._nimoBusy) {{
            setTimeout(() => startWakeWordWatcher(), 200);
        }}
    }};

    rec.onerror = (e) => {{
        pWin._wakeRec = null;
        const heardEl = document.getElementById('heardText');
        if (e.error === 'not-allowed') {{
            setNimoOn(false);
            updateUI('off', "❌ 마이크 권한이 차단됨: Safari 'AA' -> 웹사이트 설정 -> 마이크 '허용'");
            return;
        }}
        if (heardEl && e.error !== 'no-speech' && e.error !== 'aborted') {{
            heardEl.innerText = "ERR: " + e.error;
        }}
        if (isNimoOn() && !pWin._nimoBusy) {{
            setTimeout(() => startWakeWordWatcher(), 350);
        }}
    }};

    try {{ rec.start(); }} catch(e) {{
        pWin._wakeRec = null;
        setTimeout(() => startWakeWordWatcher(), 400);
    }}
}}

function toggleNimo() {{
    if (!isNimoOn()) {{
        setNimoOn(true);
        // 사용자 터치 시점에 오디오 잠금 해제 및 "악!" 재생 후 호출어 감시 시작
        playMp3B64(AK_B64, () => {{
            startWakeWordWatcher();
        }}, 1.0);
    }} else {{
        setNimoOn(false);
        pWin._nimoBusy = false;
        stopWakeWatcherOnly();
        releaseMicStream();
        updateUI('off', "니모가 대기 상태로 전환되었습니다.");
    }}
}}
</script>
"""

components.html(cockpit_hud_html, height=112)
st.session_state.last_audio_b64 = ""

# 8. 메인 콕핏 브리핑 헤더 & 우측 수동 인벤토리 호출 버튼
head_col1, head_col2 = st.columns([4, 1])
with head_col1:
  st.markdown(
      """
    <div class="briefing-header">
        <span style="font-family:'Orbitron',sans-serif; font-size:14px; font-weight:700; color:#00f3ff; letter-spacing:2px;">
            CHEF NEMO // KITCHEN BRIEFING
        </span>
        <span class="hud-badge-orange">SAY "냉장고 보여줘" / "창 닫아줘"</span>
    </div>
    """,
      unsafe_allow_html=True,
  )
with head_col2:
  if st.button("📦 INVENTORY HUD", use_container_width=True):
    st.session_state.show_hud_modal = True
    st.rerun()

# 9. 요청 시에만 부드럽게 떠오르는 3D 홀로그램 팝업 창
if st.session_state.show_hud_modal:
  db = load_db()
  ing_cards = ""
  if db["ingredients"]:
    for item, info in db["ingredients"].items():
      pct = 85 if "넉넉" in info else (40 if "반" in info else 70)
      ing_cards += f'<div class="ing-item"><div class="ing-name">◈ {item}</div><div class="ing-info">{info}</div><div class="ing-bar-bg"><div class="ing-bar-fill" style="width:{pct}%;"></div></div></div>'
  else:
    ing_cards = (
        '<div style="color:#7dd3fc;">현재 등록된 식재료가 없습니다.</div>'
    )

  hex_chips = "".join(
      [f'<div class="hex-chip">⬡ {s}</div>' for s in db["seasonings"]]
  )

  modal_html = f"""
<div class="holo-overlay">
    <div class="holo-modal-window">
        <div class="hud-title">
            <span>❄️ COLD STORAGE // INVENTORY SCANNER</span>
            <span class="hud-badge-orange">{len(db['ingredients'])} ITEMS DETECTED</span>
        </div>
        <div class="ing-grid">{ing_cards}</div>
        <div class="hud-title" style="margin-top:10px;">
            <span>🧪 SEASONING MATRIX // HEX MODULE</span>
            <span class="hud-badge-orange">{len(db['seasonings'])} READY</span>
        </div>
        <div class="hex-grid">{hex_chips}</div>
    </div>
</div>
"""
  st.markdown(modal_html, unsafe_allow_html=True)

  close_col1, close_col2 = st.columns([5, 1])
  with close_col2:
    if st.button("✖ CLOSE HUD", key="close_hud_btn", use_container_width=True):
      st.session_state.show_hud_modal = False
      st.rerun()

# 10. 대화 및 레시피 브리핑 로그 출력
for msg in st.session_state.messages:
  with st.chat_message(msg["role"]):
    st.markdown(msg["content"])
