"""app.py — entry point: Streamlit chat UI, the full secure pipeline,
behind a Google OAuth gate when [auth] secrets are configured.

Run with:  streamlit run app.py
"""

import uuid

import streamlit as st

from hr_assistant.logging_config import configure_logging
from hr_assistant.pipeline import (
    INPUT_BLOCKED_MESSAGE,
    OUTPUT_BLOCKED_MESSAGE,
    ask,
    build_hr_assistant,
)
from hr_assistant.tracing import check_langsmith_tracing

# Guardrail / cache telemetry (INPUT GUARDRAIL:, CACHE HIT, ...) goes
# through logging -> the server console / Cloud Run logs, not the chat UI.
configure_logging()
check_langsmith_tracing()  # logs once whether this run is traced

st.set_page_config(page_title="HR Policy RAG GCP", page_icon="☁️", layout="wide")

_CSS = """
<style>
.stApp {background: radial-gradient(1200px 600px at 70% -10%, #16305f 0%, #0b1530 55%, #070d1f 100%);}
[data-testid="stSidebar"] {background: #0a1226; border-right: 1px solid #1c2a4d;}
[data-testid="stHeader"] {background: transparent;}
.brand {display:flex; align-items:center; gap:.5rem; font-weight:700; font-size:1.05rem; color:#e8eefc;}
.badge {display:inline-block; padding:.15rem .6rem; border:1px solid #3b82f6; border-radius:.5rem;
        color:#7db2ff; font-size:.72rem; font-weight:700; letter-spacing:.06em; margin-bottom:.4rem;}
.side-h {color:#7f8db3; font-size:.72rem; font-weight:700; letter-spacing:.1em; margin:1.3rem 0 .5rem;}
.hero {max-width:760px; margin:2.5rem auto 1rem;}
.hero h1 {font-size:2.6rem; line-height:1.1; font-weight:800; color:#fff; margin:0 0 .4rem;}
.hero h1 span {background:linear-gradient(90deg,#4285f4,#a46bff,#ea4335,#fbbc04,#34a853);
               -webkit-background-clip:text; background-clip:text; color:transparent;}
.hero p {color:#a8b6d8; font-size:1.02rem; margin:0;}
.welcome {max-width:760px; margin:1.2rem auto; padding:1rem 1.2rem; border:1px solid #243764;
          background:rgba(20,36,76,.55); border-radius:.9rem; color:#e8eefc;}
.welcome small {display:block; color:#9fb0d6; margin-top:.3rem;}
.pills {max-width:760px; margin:.4rem auto 0; display:flex; gap:1.2rem; color:#9fb0d6; font-size:.85rem;}
[data-testid="stChatMessage"] {background:rgba(20,36,76,.45); border:1px solid #1f305a; border-radius:.9rem;}
[data-testid="stChatInput"] {border:1px solid #2b4a8f; border-radius:.9rem; background:#0d1a38;}
[data-testid="stSidebar"] .stButton>button {width:100%; justify-content:flex-start; background:transparent;
        border:1px solid transparent; color:#cfd9f3;}
[data-testid="stSidebar"] .stButton>button:hover {background:#14244c; border-color:#2b4a8f; color:#fff;}
[data-testid="stBottom"], [data-testid="stBottom"] > div {background: transparent !important;}
[data-testid="stChatInput"] > div, [data-testid="stChatInput"] textarea {background:#0d1a38 !important; color:#e8eefc;}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap:.35rem;}
[data-testid="stSidebar"] .stButton>button {min-height:2rem; padding:.15rem .6rem;}
</style>
"""
st.markdown(_CSS, unsafe_allow_html=True)

from hr_assistant import config


def _auth_configured() -> bool:
    """True only when Streamlit's [auth] block is present (i.e. the
    streamlit-auth secret is mounted, as it is on Cloud Run). Locally,
    without it, we run in open mode instead of crashing on st.user."""
    try:
        return bool(st.secrets.get("auth"))
    except Exception:
        return False


AUTH_ON = _auth_configured()

if AUTH_ON:
    if not st.user.is_logged_in:
        st.markdown(
            '<div class="hero"><div class="badge">AI PROJECT</div>'
            "<h1>HR Policy <span>RAG GCP</span></h1>"
            "<p>Please log in with your company Google account.</p></div>",
            unsafe_allow_html=True,
        )
        st.button("Log in with Google", on_click=st.login, args=("google",))
        st.stop()

    if st.user.email not in config.ALLOWED_EMPLOYEE_EMAILS:
        st.error(f"'{st.user.email}' isn't on the approved employee list.")
        st.button("Log out", on_click=st.logout)
        st.stop()


@st.cache_resource(show_spinner="Setting up the assistant (only happens once)...")
def get_agent():
    return build_hr_assistant()  # (agent, cache) — the guarded, cached, clean-collection stack


agent, cache = get_agent()

if "thread_id" not in st.session_state:
    # One thread_id per browser session — keeps this conversation's memory
    # separate from any other visitor's.
    st.session_state.thread_id = str(uuid.uuid4())
if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending" not in st.session_state:
    st.session_state.pending = None

# Sidebar buttons set `pending`; the chat loop below answers it like a typed question.
CATEGORY_QUESTIONS = {
    "🌴 Leave": "How many days of annual leave do I get?",
    "🏠 Work From Home": "What is the work-from-home policy?",
    "🧾 Reimbursements": "How do I get an expense reimbursed?",
    "📝 Notice Period": "What is the notice period if I resign?",
    "⚖️ Code of Conduct": "What does the code of conduct cover?",
    "👶 Maternity & Paternity": "How long is maternity leave?",
    "✈️ Travel Expense": "What are the travel expense rules?",
    "🎉 Holidays": "What are the company holidays?",
    "🧪 Probation": "How long is the probation period?",
    "🚪 Exit Process": "What are the steps of the exit process?",
}


def _new_chat():
    st.session_state.thread_id = str(uuid.uuid4())
    st.session_state.messages = []
    st.session_state.pending = None


with st.sidebar:
    st.markdown('<div class="badge">AI PROJECT</div>', unsafe_allow_html=True)
    st.markdown('<div class="brand">☁️ HR Policy Assistant</div>', unsafe_allow_html=True)
    st.button("➕ New Chat", on_click=_new_chat)

    st.markdown('<div class="side-h">POLICY SEARCH</div>', unsafe_allow_html=True)
    with st.form("policy_search", clear_on_submit=True, border=False):
        q = st.text_input("Search", placeholder="Search policies...", label_visibility="collapsed")
        if st.form_submit_button("🔍 Search") and q.strip():
            st.session_state.pending = q.strip()

    st.markdown('<div class="side-h">HR CATEGORIES</div>', unsafe_allow_html=True)
    for label, starter in CATEGORY_QUESTIONS.items():
        if st.button(label, key=f"cat_{label}"):
            st.session_state.pending = starter

    st.markdown('<div class="side-h">CHAT HISTORY (THIS SESSION)</div>', unsafe_allow_html=True)
    asked = [m["content"] for m in st.session_state.messages if m["role"] == "user"]
    if asked:
        for text in reversed(asked[-6:]):
            st.caption("💬 " + (text if len(text) < 44 else text[:41] + "..."))
    else:
        st.caption("No questions yet.")

    st.markdown('<div class="side-h">SETTINGS</div>', unsafe_allow_html=True)
    with st.expander("⚙️ Settings"):
        st.caption(f"🛡️ Safety guardrail: {config.GUARDRAIL_PROVIDER}")
        if AUTH_ON:
            st.caption(f"Logged in as {st.user.email}")
            st.button("Log out", on_click=st.logout)
        else:
            st.warning("Open local mode — Google login is not configured.")

if not st.session_state.messages:
    st.markdown(
        '<div class="hero"><div class="badge">AI PROJECT</div>'
        "<h1>HR Policy <span>RAG GCP</span></h1>"
        "<p>From HR queries to trusted, cited answers — built on your company's real policy documents.</p></div>"
        '<div class="welcome">🤖 <b>How can I help you today?</b>'
        "<small>Ask about leave policy, work-from-home, reimbursements, notice period, "
        "or any other HR policy.</small></div>"
        '<div class="pills"><span>📄 Cited answers</span><span>🛡️ Secure &amp; compliant</span>'
        "<span>☁️ Production ready</span></div>",
        unsafe_allow_html=True,
    )

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

typed = st.chat_input("Type your question here...")
question = typed or st.session_state.pending
st.session_state.pending = None

if question:
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            answer = ask(agent, cache, question, thread_id=st.session_state.thread_id)
        if answer in (INPUT_BLOCKED_MESSAGE, OUTPUT_BLOCKED_MESSAGE):
            st.warning(answer)
        else:
            st.markdown(answer)

    # Keep the visible transcript in step with the agent's own memory:
    #  - input block  -> ask() kept the prompt out of memory entirely; keep
    #    it out of the transcript too (just the ephemeral warning above).
    #  - output block -> ask() recorded [question, blocked notice] in memory;
    #    mirror that here.
    #  - normal answer / cache hit -> recorded in memory; mirror it here.
    if answer != INPUT_BLOCKED_MESSAGE:
        st.session_state.messages.append({"role": "user", "content": question})
        st.session_state.messages.append({"role": "assistant", "content": answer})
        st.rerun()
