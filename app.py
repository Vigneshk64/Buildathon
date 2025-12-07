# ----------------------------------------------------
# app.py — FINAL BUILDATHON VERSION (Ready for Demo)
# ----------------------------------------------------
import streamlit as st
import os
import re
import random
from datetime import datetime, UTC
from pypdf import PdfReader
import google.generativeai as genai
from bson import ObjectId
import time
import toml 

from db import get_db

# ----------------------------------------------------
# CUSTOM CSS (Pro UI Pack + Badges)
# ----------------------------------------------------
st.markdown("""
<style>
    /* Gradient Buttons */
    div.stButton > button {
        background: linear-gradient(45deg, #FF4B4B, #FF914D);
        color: white;
        border: none;
        border-radius: 8px;
        font-weight: bold;
        transition: 0.3s;
    }
    div.stButton > button:hover {
        transform: scale(1.02);
        box-shadow: 0px 4px 15px rgba(255, 75, 75, 0.4);
    }
    
    /* Input Fields */
    input[type="text"], input[type="password"] {
        border-radius: 8px !important;
        border: 1px solid #333 !important;
        padding: 10px !important;
    }
    
    /* Sidebar Styling */
    section[data-testid="stSidebar"] {
        background-color: #1E1E1E;
    }
    
    /* Cards for History */
    div.css-1r6slb0 {
        background-color: #2D2D2D;
        padding: 15px;
        border-radius: 10px;
        margin-bottom: 10px;
    }

    /* BADGE CARDS */
    .badge-card {
        background: linear-gradient(135deg, #FFD700, #FDB931);
        color: black;
        padding: 8px 15px;
        border-radius: 20px;
        margin: 5px;
        display: inline-block;
        font-weight: bold;
        box-shadow: 0px 4px 10px rgba(255, 215, 0, 0.3);
        border: 2px solid #fff;
    }

    /* Leaderboard Styling */
    .leaderboard-row {
        background-color: #262730;
        padding: 10px;
        border-radius: 5px;
        margin-bottom: 5px;
        border-left: 4px solid #FF4B4B;
    }
</style>
""", unsafe_allow_html=True)

# ----------------------------------------------------
# Streamlit Config & Database
# ----------------------------------------------------
st.set_page_config(page_title="Smart AI Tutor", layout="wide")

try:
    db = get_db()
    pdfs_col = db["pdf_pool"]
    quizzes_col = db["quiz_history"]
    users_col = db["users"]
except Exception as e:
    st.error(f"Database Connection Error: {e}")
    st.stop()

# ----------------------------------------------------
# Gemini Setup (Fixed to read secret.toml)
# ----------------------------------------------------
try:
    # 1. Try loading from the file first
    secrets = toml.load("secret.toml")
    if "GEMINI_API_KEY" in secrets:
        os.environ["GEMINI_API_KEY"] = secrets["GEMINI_API_KEY"]
except Exception:
    # If file fails, maybe it's in the .streamlit folder
    try:
        secrets = toml.load(".streamlit/secret.toml")
        if "GEMINI_API_KEY" in secrets:
            os.environ["GEMINI_API_KEY"] = secrets["GEMINI_API_KEY"]
    except:
        pass

# 2. Now check if we have it
if "GEMINI_API_KEY" not in os.environ:
    st.error("❌ Critical Error: GEMINI_API_KEY is missing from secret.toml")
    st.stop()

genai.configure(api_key=os.environ["GEMINI_API_KEY"])
model = genai.GenerativeModel("gemini-2.5-flash")

# ----------------------------------------------------
# Helper Functions
# ----------------------------------------------------
def extract_pdf_text(file):
    try:
        reader = PdfReader(file)
        text = ""
        for p in reader.pages:
            content = p.extract_text()
            if content:
                text += content + "\n"
        return text.strip()
    except Exception as e:
        st.error(f"PDF extract failed: {e}")
        return None

def save_pdf_to_db(title, uploaded_by, text, public=True):
    doc = {
        "title": title,
        "uploaded_by": uploaded_by,
        "is_public": bool(public),
        "pdf_text": text,
        "created_at": datetime.now(UTC)
    }
    res = pdfs_col.insert_one(doc)
    return str(res.inserted_id)

def get_public_pdfs():
    return list(pdfs_col.find({"is_public": True}).sort("created_at", -1))

def save_quiz_attempt(user, pdf_title, mode, qs, ideals, answers, score, weakness):
    doc = {
        "user": user,
        "pdf_title": pdf_title,
        "mode": mode,
        "questions": [
            {"q": q, "ideal": i, "answer": a}
            for q, i, a in zip(qs, ideals, answers)
        ],
        "score": score,
        "weakness": weakness,
        "created_at": datetime.now(UTC)
    }
    quizzes_col.insert_one(doc)

def award_badges(user, score):
    user_doc = users_col.find_one({"user": user})
    badges = user_doc.get("badges", []) if user_doc else []
    new = []

    if score >= 9 and "Gold Performer" not in badges:
        users_col.update_one({"user": user}, {"$push": {"badges": "Gold Performer"}})
        new.append("Gold Performer")

    attempts = quizzes_col.count_documents({"user": user})
    if attempts == 1 and "First Quiz" not in badges:
        users_col.update_one({"user": user}, {"$push": {"badges": "First Quiz"}})
        new.append("First Quiz")

    return new

def get_user_history(user):
    return list(quizzes_col.find({"user": user}).sort("created_at", -1))

def get_leaderboard(limit=10):
    pipeline = [
        {"$group": {"_id": "$user", "avg_score": {"$avg": "$score"}, "attempts": {"$sum": 1}}},
        {"$sort": {"avg_score": -1}},
        {"$limit": limit}
    ]
    res = list(quizzes_col.aggregate(pipeline))
    for r in res:
        r["display"] = r["_id"]
    return res

def generate_questions(text, mode_instruction, history=""):
    rand_seed = random.randint(1, 99999)
    prompt = f"""
[Random Seed: {rand_seed}]
You are an expert tutor. 
Your Role & Task: {mode_instruction}

Student's Weakness History: {history} (Focus on these if relevant)

Based ONLY on the provided text, generate exactly 5 unique questions and answers.
Format exactly as follows (keep Q1: and A1: markers clear):

Q1: [Question text]
A1: [Answer text]
Q2: [Question text]
A2: [Answer text]
...
(text below)
{text}
"""
    # High temperature for creativity/randomness
    resp = model.generate_content(prompt, generation_config={"temperature": 0.9})
    return resp.text

def evaluate_answers(qa, user_answers):
    prompt = "You are a strict examiner.\nReturn format exactly like this:\nScore: [0-10]\nWeakness: [Short phrase or None]\nFeedback: [One sentence]\n"
    for (q, ideal), user in zip(qa, user_answers):
        prompt += f"\nQ: {q}\nIdeal: {ideal}\nStudent Answer: {user}\n"
    resp = model.generate_content(prompt)
    return resp.text

def parse_eval(text):
    match = re.search(r"Score:\s*(\d+)", text)
    score = int(match.group(1)) if match else 0
    weak_match = re.search(r"Weakness:\s*(.*)", text)
    weakness = weak_match.group(1).strip() if weak_match else None
    if weakness and weakness.lower() == "none":
        weakness = None
    return score, weakness, text

# ----------------------------------------------------
# USER LOGIN (PRO VERSION)
# ----------------------------------------------------
if "user" not in st.session_state:
    st.session_state.user = None

st.sidebar.title("🔐 Access Portal")

if st.session_state.user:
    st.sidebar.success(f"🟢 Online: {st.session_state.user}")
    if st.sidebar.button("Logout"):
        st.session_state.user = None
        st.rerun()
else:
    tab1, tab2 = st.sidebar.tabs(["Login", "Sign Up"])

    with tab1: # Login Tab
        l_user = st.text_input("Username", key="l_user")
        l_pass = st.text_input("Password", type="password", key="l_pass")
        if st.button("Login Now"):
            user_data = users_col.find_one({"user": l_user})
            if user_data and user_data.get("password") == l_pass:
                st.session_state.user = l_user
                st.success("Welcome back!")
                st.rerun()
            else:
                st.error("Invalid credentials")

    with tab2: # Sign Up Tab
        s_user = st.text_input("New Username", key="s_user")
        s_pass = st.text_input("New Password", type="password", key="s_pass")
        if st.button("Create Account"):
            if users_col.find_one({"user": s_user}):
                st.error("User exists!")
            else:
                users_col.insert_one({
                    "user": s_user,
                    "password": s_pass, 
                    "created_at": datetime.now(UTC),
                    "badges": []
                })
                st.success("Account created! Go to Login.")

if not st.session_state.user:
    st.markdown("## 👋 Welcome to AI Tutor")
    st.info("Please Login or Sign Up in the sidebar to continue.")
    st.stop()

username = st.session_state.user

# ----------------------------------------------------
# ADMIN PANEL (Manage Users + PDFs + History)
# ----------------------------------------------------
ADMIN_SECRET = os.environ.get("ADMIN_SECRET")

if username.lower() == "admin":
    st.sidebar.warning("Admin Mode Enabled")
    secret_input = st.sidebar.text_input("Enter admin secret:", type="password")

    if secret_input == ADMIN_SECRET:
        st.sidebar.success("Admin verified")

        # 1. DELETE HISTORY
        if st.sidebar.button("🗑️ Delete ALL Quiz History"):
            quizzes_col.delete_many({})
            st.sidebar.success("History wiped!")

        st.sidebar.markdown("---")

        # 2. MANAGE USERS
        st.sidebar.subheader("👤 Manage Users")
        all_users = list(users_col.find())
        for u in all_users:
            if u['user'] == "admin": continue # Protect Admin
            
            c1, c2 = st.sidebar.columns([3, 1])
            c1.write(f"{u['user']}")
            if c2.button("❌", key=f"del_{u['_id']}"):
                users_col.delete_one({"_id": u["_id"]})
                quizzes_col.delete_many({"user": u["user"]})
                st.sidebar.error(f"Removed {u['user']}")
                st.rerun()

        st.sidebar.markdown("---")

        # 3. MANAGE PDFS (New Feature!)
        st.sidebar.subheader("📄 Manage PDFs")
        all_pdfs = list(pdfs_col.find())
        
        if not all_pdfs:
            st.sidebar.info("No PDFs uploaded.")
        
        for p in all_pdfs:
            c1, c2 = st.sidebar.columns([3, 1])
            c1.write(f"{p['title'][:15]}...") # Show first 15 chars
            
            if c2.button("❌", key=f"del_pdf_{p['_id']}"):
                pdfs_col.delete_one({"_id": p["_id"]})
                st.sidebar.error(f"Deleted PDF!")
                st.rerun()

    else:
        if secret_input:
            st.sidebar.error("Wrong secret!")

# ----------------------------------------------------
# MAIN UI
# ----------------------------------------------------
st.title("🎓 Smart AI Tutor")

col_left, col_right = st.columns([2, 1])

# PROFILE / LEADERBOARD (UPDATED WITH CARDS)
with col_right:
    st.subheader("Your Profile")
    user_doc = users_col.find_one({"user": username}) or {}
    badges = user_doc.get("badges", [])
    
    # 1. Render Badges as Cards
    st.write("🏆 **Badges Earned:**")
    if badges:
        badge_html = ""
        for b in badges:
            badge_html += f'<span class="badge-card">✨ {b}</span>'
        st.markdown(badge_html, unsafe_allow_html=True)
    else:
        st.info("No badges yet. Complete a quiz to earn one!")

    st.markdown("---")

    # 2. Render Leaderboard with Custom Styling
    st.subheader("🏆 Leaderboard")
    leaders = get_leaderboard()
    
    if not leaders:
        st.write("No data yet.")
    else:
        for i, r in enumerate(leaders, start=1):
            # Add a trophy icon for top 3
            icon = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else f"{i}."
            
            # HTML for a nice row
            st.markdown(f"""
            <div class="leaderboard-row">
                <b>{icon} {r['display']}</b> <br>
                <span style="color:gray; font-size:0.9em;">Avg Score: {round(r['avg_score'], 1)} • Attempts: {r['attempts']}</span>
            </div>
            """, unsafe_allow_html=True)

# MAIN WORK AREA
with col_left:
    st.header("Upload PDF")
    pdf_file = st.file_uploader("Upload syllabus / question paper", type="pdf")
    title = st.text_input("PDF Title")
    public = st.checkbox("Make public", value=True)

    if pdf_file and st.button("Save PDF"):
        txt = extract_pdf_text(pdf_file)
        if txt:
            pdf_id = save_pdf_to_db(title or pdf_file.name, username, txt, public)
            st.success("PDF saved successfully")

    st.header("Select PDF Source")
    source_options = ["Upload above"]
    public_pdfs = get_public_pdfs()
    for p in public_pdfs:
        source_options.append(f"{p['_id']} | {p['title']}")

    chosen = st.selectbox("Choose", source_options)

    # extract PDF text
    pdf_text = None
    pdf_title = None

    if chosen != "Upload above":
        pdf_id = chosen.split("|")[0].strip()
        doc = pdfs_col.find_one({"_id": ObjectId(pdf_id)})
        pdf_text = doc["pdf_text"]
        pdf_title = doc["title"]
    else:
        if pdf_file:
            pdf_text = extract_pdf_text(pdf_file)
            pdf_title = title or pdf_file.name

    st.header("Generate Questions")

    mode = st.selectbox("Study Mode", [
        "Viva Voce",
        "Semester Exam",
        "Revision"
    ])

    instructions = {
        "Viva Voce": "ACT AS AN ORAL EXAMINER. Ask 5 short, tricky conceptual questions (Why? How?). No definitions. Keep it conversational.",
        "Semester Exam": "ACT AS A PROFESSOR. Ask 5 long descriptive questions (Explain in detail, Compare, Discuss). Test deep theory.",
        "Revision": "ACT AS A QUIZ MASTER. Ask 5 high-speed, direct questions about key definitions and terms. Focus on memory recall."
    }

    recent = list(quizzes_col.find({"user": username}).sort("created_at", -1).limit(5))
    weak = [x.get("weakness") for x in recent if x.get("weakness")]
    history_context = "Student struggles with: " + ", ".join(weak) if weak else ""

    if st.button("Generate"):
        if not pdf_text:
            st.error("No PDF selected or uploaded.")
        else:
            with st.spinner("AI is thinking..."):
                out = generate_questions(pdf_text, instructions[mode], history_context)
            
            # --- ROBUST PARSING (Fixes "AI format invalid") ---
            # We use Regex to capture multi-line Questions and Answers
            raw_qs = re.findall(r"Q\d+[:\.]\s*(.*?)(?=\n+A\d+[:\.]|$)", out, re.DOTALL)
            raw_as = re.findall(r"A\d+[:\.]\s*(.*?)(?=\n+Q\d+[:\.]|$)", out, re.DOTALL)
            
            if not raw_qs or not raw_as:
                st.error("AI output format mismatch. Showing raw response below. Try 'Generate' again.")
                st.text(out)
            else:
                qs = [q.strip() for q in raw_qs]
                ans = [a.strip() for a in raw_as]
                
                qa = []
                count = min(len(qs), len(ans))
                for i in range(count):
                    qa.append((qs[i], ans[i]))

                st.session_state.qa = qa
                st.session_state.pdf_title = pdf_title
                st.success("Questions Generated Successfully!")

    # Answer section
    if st.session_state.get("qa"):
        st.header("Answer Questions")
        answers = []
        for idx, (q, ideal) in enumerate(st.session_state.qa):
            st.markdown(f"**Q{idx+1}:** {q}")
            ans = st.text_area(f"Your Answer {idx+1}", key=f"a{idx}")
            answers.append(ans)

        if st.button("Submit"):
            if not all(a.strip() for a in answers):
                st.warning("Answer all questions")
            else:
                with st.spinner("Grading..."):
                    raw = evaluate_answers(st.session_state.qa, answers)
                score, weakness, formatted = parse_eval(raw)

                qs = [q for q, _ in st.session_state.qa]
                ideals = [i for _, i in st.session_state.qa]

                save_quiz_attempt(username, st.session_state.pdf_title, mode, qs, ideals, answers, score, weakness)
                earned = award_badges(username, score)

                st.success(f"Score: {score}/10")
                if earned:
                    st.balloons()
                    st.info("New badges: " + ", ".join(earned))
                st.text(formatted)
                st.session_state.qa = None

    # History
    st.header("History")
    for h in get_user_history(username):
        dt = h["created_at"].strftime("%Y-%m-%d %H:%M")
        st.write(f"{dt} | {h['pdf_title']} | {h['mode']} | Score {h['score']} | Weak: {h['weakness']}")