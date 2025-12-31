import streamlit as st
import requests
import json
import re
import os
from dotenv import load_dotenv
import pandas as pd
import hashlib
import google.generativeai as genai
from sqlalchemy.orm import Session
from sqlalchemy import func, Column, Integer, String, Text
from sqlalchemy.exc import OperationalError
from backend.database import SessionLocal, engine
from backend.models import Base, User, Attempt, PracticeTestLink, ExamType, SubjectType, MathQuestion, EnglishQuestion, Passage

# --- CONFIGURATION ---
st.set_page_config(page_title="PrepMaster AI", layout="wide")

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
JSON_SOURCE_URL = os.getenv("JSON_SOURCE_URL")
ENGLISH_SOURCE_URL = os.getenv("ENGLISH_SOURCE_URL")

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel('gemini-2.5-flash')
else:
    model = None

if not JSON_SOURCE_URL:
    st.warning("JSON_SOURCE_URL not set; automatic import disabled.")

if not ENGLISH_SOURCE_URL:
    st.warning("ENGLISH_SOURCE_URL not set; PineSAT fetch disabled.")

# --- HELPERS ---
def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

def extract_number(text):
    match = re.search(r'\d+', str(text))
    return int(match.group()) if match else 0

def get_ai_insight(q_text, correct, user_ans, expl):
    if user_ans == correct: return "Correct! Well done."
    if model is None:
        return "AI unavailable (no API key)."
    try:
        return model.generate_content(f"Q: {q_text}\nCorrect: {correct}\nUser: {user_ans}\nExpl: {expl}\nExplain error briefly.").text
    except Exception:
        return "AI unavailable."

# --- IMPORTER ---
def fetch_and_store_questions(db: Session):
    try:
        if not JSON_SOURCE_URL:
            return "Importer disabled: JSON_SOURCE_URL not configured."
        response = requests.get(JSON_SOURCE_URL)
        data = response.json()
        
        # Check existing IDs in both tables
        existing_ids = {q[0] for q in db.query(MathQuestion.source_id).all()}
        existing_ids.update({q[0] for q in db.query(EnglishQuestion.source_id).all()})
        count_q = 0
        count_link = 0
        id_map = {} # Map original JSON ID to Hash ID for linking
        passage_cache = {} # Cache to prevent duplicate passage inserts in same session
        errors = []

        # PASS 1: QUESTIONS
        def add_qs(q_list, ModelClass):
            added = 0
            for item in q_list:
                if not isinstance(item, dict): continue
                
                # Wrapper: Handle nested 'question' dicts or flat structures
                inner = item
                if 'question' in item and isinstance(item['question'], dict):
                    inner = item['question']
                
                # Robust field extraction
                q_text = inner.get('question') or inner.get('prompt') or inner.get('text') or inner.get('body') or inner.get('stem') or inner.get('question_text')
                if not q_text: continue

                # Extract passage and choices for hash
                choices = inner.get('choices') or inner.get('options') or inner.get('answers') or inner.get('option') or inner.get('answer_choices') or {}
                passage = inner.get('paragraph') or inner.get('passage') or inner.get('stimulus') or inner.get('intro') or inner.get('passage_text') or ''
                ans = inner.get('correct_answer') or inner.get('answer') or inner.get('correct') or inner.get('correctAnswer') or inner.get('correct_choice')

                # ID Logic: Force content-based hash to ensure all unique questions are captured
                content_sig = f"{str(q_text).strip()}_{json.dumps(choices, sort_keys=True)}_{str(passage).strip()}_{str(ans).strip()}"
                s_id = hashlib.md5(content_sig.encode()).hexdigest()
                
                # Map JSON ID to Hash ID
                raw_id = inner.get('id') or item.get('id') or inner.get('_id') or inner.get('uid')
                if raw_id: id_map[str(raw_id).strip()] = s_id

                if s_id in existing_ids: continue
                
                # Prepare common fields
                q_data = {
                    "source_id": s_id,
                    "exam_type": ExamType.SAT,
                    "year": 2024,
                    "question_text": q_text,
                    "choices_json": json.dumps(choices),
                    "correct_answer": ans,
                    "explanation": inner.get('explanation', '')
                }

                # Handle Passage Normalization for English
                if ModelClass == EnglishQuestion:
                    if passage:
                        p_hash = hashlib.md5(passage.encode()).hexdigest()
                        if p_hash not in passage_cache:
                            # Check DB or create new
                            p_obj = db.query(Passage).filter(Passage.text == passage).first()
                            if not p_obj:
                                p_obj = Passage(text=passage)
                                db.add(p_obj); db.flush() # Flush to get ID
                            passage_cache[p_hash] = p_obj.id
                        q_data["passage_id"] = passage_cache[p_hash]
                else:
                    q_data["passage_text"] = passage

                db.add(ModelClass(**q_data))
                existing_ids.add(s_id)
                added += 1
            return added

        if 'math' in data: count_q += add_qs(data.get('math', []), MathQuestion)
        if 'english' in data: count_q += add_qs(data.get('english', []), EnglishQuestion)
        
        # Fetch additional English questions from PineSAT
        try:
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"}
            resp_eng = requests.get(ENGLISH_SOURCE_URL, headers=headers, timeout=10)
            if resp_eng.status_code == 200:
                data_eng = resp_eng.json()
                # Handle list or dict wrapper
                if isinstance(data_eng, list):
                    eng_list = data_eng
                else:
                    eng_list = data_eng.get('questions') or data_eng.get('english') or data_eng.get('data') or []
                
                added_pine = add_qs(eng_list, EnglishQuestion)
                count_q += added_pine
            else:
                errors.append(f"PineSAT Error: Status {resp_eng.status_code}")
        except Exception as e:
            errors.append(f"PineSAT Failed: {str(e)}")
            print(f"PineSAT Sync Warning: {e}")

        db.commit()

        # PASS 2: TEST LINKS
        db.query(PracticeTestLink).delete()
        
        if 'practice_test' in data:
            for test in data['practice_test']:
                t_num = extract_number(test.get('name', '0'))
                if t_num == 0: continue

                for mod_key in ['module_1', 'module_2', 'module_3', 'module_4']:
                    if mod_key in test and isinstance(test[mod_key], list):
                        mod_num = int(mod_key.split('_')[1])
                        for q_id in test[mod_key]:
                            raw_q_id = str(q_id).strip()
                            # Use mapped hash ID if available, else fallback to raw
                            db.add(PracticeTestLink(
                                test_number=t_num,
                                module_number=mod_num,
                                question_source_id=id_map.get(raw_q_id, raw_q_id)
                            ))
                            count_link += 1
        db.commit()
        err_str = f" | ⚠️ {'; '.join(errors)}" if errors else ""
        return f"✅ Added {count_q} New Questions. Created {count_link} Links.{err_str}"

    except Exception as e:
        db.rollback()
        return f"Error: {str(e)}"

# --- PAGES ---
def login_page():
    col1, col2 = st.columns([3, 2], gap="large")
    with col1:
        st.image("https://images.unsplash.com/photo-1497633762265-9d179a990aa6", use_container_width=True)
    with col2:
        st.title("🔐 PrepMaster AI")
        with st.form("login"):
            u = st.text_input("Username")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Login"):
                Base.metadata.create_all(bind=engine)
                db = SessionLocal()
                if not db.query(User).filter(User.username=="admin").first():
                    db.add(User(username="admin", hashed_password="password123", is_admin=True))
                    db.commit()
                
                user = db.query(User).filter(User.username==u, User.hashed_password==p).first()
                if user:
                    st.session_state.update({'authenticated': True, 'user_id': user.id, 'is_admin': user.is_admin, 'username': u})
                    st.rerun()
                else: st.error("Invalid Credentials")

def main_app():
    st.sidebar.title(f"User: {st.session_state['username']}")
    opts = ["Practice", "Dashboard"]
    if st.session_state.get('is_admin'): opts.append("Admin")
    menu = st.sidebar.radio("Menu", opts)
    if st.sidebar.button("Logout"): st.session_state.clear(); st.rerun()
    
    db = next(get_db())

    # --- PRACTICE ---
    if menu == "Practice":
        st.header("📝 Practice Hub")
        
        if st.session_state.get('quiz_stage') == "PAUSED":
            st.warning("⏸️ Session Paused")
            c1, c2, c3 = st.columns(3)
            if c1.button("Resume"): st.session_state['quiz_stage'] = "IN_PROGRESS"; st.rerun()
            if c2.button("Save & Exit"): st.session_state['quiz_stage'] = "SAVED"; st.rerun()
            if c3.button("Start Over"): st.session_state['quiz_stage'] = None; st.rerun()
            return

        if st.session_state.get('quiz_stage') != "IN_PROGRESS":
            if st.session_state.get('quiz_stage') == "SAVED":
                st.info("💾 Saved session found.")
                if st.button("Resume"): st.session_state['quiz_stage'] = "IN_PROGRESS"; st.rerun()
                st.divider()

            c1, c2 = st.columns(2)
            with c1: mode = st.radio("Mode", ["Full Test", "Random Drill"], horizontal=True)
            with c2: 
                exam_sel = st.radio("Exam Type", ["SAT", "PSAT"], horizontal=True)
                exam_enum = ExamType.SAT if exam_sel == "SAT" else ExamType.PSAT
            
            if mode == "Full Test":
                tests = [r[0] for r in db.query(PracticeTestLink.test_number).distinct().order_by(PracticeTestLink.test_number).all()]
                if not tests: st.warning("No tests synced."); return
                
                sel_t = st.selectbox("Select Test", tests, format_func=lambda x: f"Practice Test #{x}")
                
                if st.button("Start Test"):
                    st.session_state['module_ids'] = {}
                    st.session_state['current_test_number'] = sel_t
                    
                    # Helper to fetch IDs
                    def fetch_module_ids(t_num, m_num, Model, q_type):
                        links = db.query(PracticeTestLink.question_source_id)\
                                  .filter(PracticeTestLink.test_number == t_num, PracticeTestLink.module_number == m_num)\
                                  .order_by(PracticeTestLink.id).all()
                        src_ids = [l[0] for l in links]
                        if not src_ids: return []
                        
                        # Query specific table ONLY using ID column
                        chk_ids = [int(x) for x in src_ids if str(x).isdigit()]
                        if not chk_ids: return []
                        
                        qs = db.query(Model.id).filter(Model.id.in_(chk_ids), Model.exam_type == exam_enum).all()
                        valid_ids = {q.id for q in qs}
                        
                        return [(int(sid), q_type) for sid in src_ids if str(sid).isdigit() and int(sid) in valid_ids]

                    # Map M1/M2 -> English, M3/M4 -> Math
                    for m in [1, 2]: st.session_state['module_ids'][f"M{m}"] = fetch_module_ids(sel_t, m, EnglishQuestion, 'ELA')
                    for m in [3, 4]: st.session_state['module_ids'][f"M{m}"] = fetch_module_ids(sel_t, m, MathQuestion, 'MATH')
                    
                    st.session_state['mod_order'] = ["M1", "M2", "M3", "M4"]
                    st.session_state['curr_mod'] = 0
                    st.session_state['curr_q'] = 0
                    st.session_state['answers'] = {}
                    st.session_state['quiz_stage'] = "IN_PROGRESS"
                    st.rerun()

            else: # Drill
                c1, c2 = st.columns(2)
                with c1:
                    drill_subj = st.selectbox("Subject", ["Math", "English"])
                with c2:
                    drill_qty = st.number_input("Number of Questions", min_value=1, max_value=50, value=10)
                
                if st.button("Start Random Drill"):
                    ModelClass = MathQuestion if drill_subj == "Math" else EnglishQuestion
                    qs = db.query(ModelClass).filter(ModelClass.exam_type == exam_enum).order_by(func.random()).limit(drill_qty).all()
                    
                    if not qs: st.error("No questions found.")
                    else:
                        st.session_state['drill_subject'] = drill_subj
                        st.session_state['current_test_number'] = None
                        st.session_state['module_ids'] = {"DRILL": [(q.id, 'MATH' if drill_subj == "Math" else 'ELA') for q in qs]}
                        st.session_state['mod_order'] = ["DRILL"]
                        st.session_state['curr_mod'] = 0; st.session_state['curr_q'] = 0; st.session_state['answers'] = {}
                        st.session_state['drill_submitted'] = False
                        st.session_state['ai_insight'] = {}
                        st.session_state['quiz_stage'] = "IN_PROGRESS"; st.rerun()

        else: # QUIZ RUNNER
            mod_keys = st.session_state['mod_order']
            curr_mod = mod_keys[st.session_state['curr_mod']]
            q_ids = st.session_state['module_ids'][curr_mod]
            names = {"M1": "Reading 1", "M2": "Reading 2", "M3": "Math 1", "M4": "Math 2"}
            
            t_num = st.session_state.get('current_test_number')
            title = f"📍 {names.get(curr_mod, curr_mod)}"
            if t_num: title = f"📍 Practice Test #{t_num} - {names.get(curr_mod, curr_mod)}"
            
            c1, c2 = st.columns([6, 1])
            with c1: st.subheader(title)
            with c2: 
                if st.button("🏠 Home"):
                    st.session_state['quiz_stage'] = "PAUSED"
                    st.rerun()

            if not q_ids:
                st.info("Empty Module."); 
                if st.button("Next"): 
                    if st.session_state['curr_mod'] < len(mod_keys)-1: st.session_state['curr_mod'] += 1; st.rerun()
                    else: st.session_state['quiz_stage'] = "REVIEW"; st.rerun()
            else:
                idx = st.session_state['curr_q']
                
                # Fetch Question Object
                q_id, q_type = q_ids[idx]
                Model = MathQuestion if q_type == 'MATH' else EnglishQuestion
                
                q = db.query(Model).get(q_id)
                
                st.progress((idx+1)/len(q_ids))
                st.caption(f"Question {idx+1} of {len(q_ids)}")
                
                if q_type == 'ELA' and q.passage:
                    st.markdown(f"{q.passage.text}")
                    st.divider()
                elif q_type == 'MATH' and q.passage_text:
                    st.markdown(f"{q.passage_text}")
                    st.divider()

                st.markdown(f"**Q:** {q.question_text}")
                
                try: opts = json.loads(q.choices_json)
                except: opts = {}
                sel = st.radio("Answer", list(opts.keys()), format_func=lambda x: f"{x}: {opts[x]}", key=f"{curr_mod}_{q.id}")
                
                if curr_mod == "DRILL":
                    if not st.session_state.get('drill_submitted'):
                        if st.button("Check Answer"):
                            st.session_state['drill_submitted'] = True
                            st.session_state['answers'][f"{curr_mod}|{q_type}|{q.id}"] = sel
                            st.rerun()
                    else:
                        correct = q.correct_answer
                        if sel == correct: st.success("✅ Correct!")
                        else: st.error(f"❌ Incorrect. The correct answer is {correct}.")
                        
                        st.markdown(f"**Explanation:** {q.explanation}")
                        
                        # AI Insight
                        insight_key = f"{q.id}_{sel}"
                        if 'ai_insight' not in st.session_state: st.session_state['ai_insight'] = {}
                        
                        if insight_key not in st.session_state['ai_insight']:
                            with st.spinner("🤖 Generating AI Insight..."):
                                st.session_state['ai_insight'][insight_key] = get_ai_insight(q.question_text, correct, sel, q.explanation)
                        
                        st.info(f"🤖 **AI Insight:** {st.session_state['ai_insight'][insight_key]}")

                        if st.button("Next Question"):
                            st.session_state['drill_submitted'] = False
                            if idx < len(q_ids)-1: st.session_state['curr_q'] += 1; st.rerun()
                            else:
                                # End of drill
                                for key, ans in st.session_state['answers'].items():
                                    mod, qtype, qid = key.split('|')
                                    qid = int(qid)
                                    qq = None
                                    if qtype == 'MATH': qq = db.query(MathQuestion).get(qid)
                                    elif qtype == 'ELA': qq = db.query(EnglishQuestion).get(qid)
                                    if qq: db.add(Attempt(user_id=st.session_state['user_id'], question_id=qid, selected_answer=ans, is_correct=(ans==qq.correct_answer), mode="DRILL", subject=qtype))
                                db.commit()
                                st.session_state['quiz_stage'] = "REVIEW"; st.rerun()
                else:
                    if st.button("Next"):
                        # Store answer with module key to identify table later
                        st.session_state['answers'][f"{curr_mod}|{q_type}|{q.id}"] = sel
                        if idx < len(q_ids)-1: st.session_state['curr_q'] += 1; st.rerun()
                        elif st.session_state['curr_mod'] < len(mod_keys)-1: 
                            st.session_state['curr_mod'] += 1; st.session_state['curr_q'] = 0; st.rerun()
                        else:
                            for key, ans in st.session_state['answers'].items():
                                mod, qtype, qid = key.split('|')
                                qid = int(qid)
                                qq = None
                                if qtype == 'MATH': qq = db.query(MathQuestion).get(qid)
                                elif qtype == 'ELA': qq = db.query(EnglishQuestion).get(qid)
                                
                                if qq: db.add(Attempt(user_id=st.session_state['user_id'], question_id=qid, selected_answer=ans, is_correct=(ans==qq.correct_answer), mode="TEST", subject=qtype))
                            db.commit()
                            st.session_state['quiz_stage'] = "REVIEW"; st.rerun()

    # --- DASHBOARD ---
    elif menu == "Dashboard":
        st.header("📊 AI Performance Dashboard")
        attempts = db.query(Attempt).filter(Attempt.user_id == st.session_state['user_id']).order_by(Attempt.timestamp.desc()).all()

        if not attempts:
            st.info("No practice data found. Complete a drill or test to see insights.")
        else:
            tab1, tab2 = st.tabs(["📈 Random Drill Analysis", "📝 Full Test Analysis"])
            
            def render_analysis(mode_label, mode_key):
                # Filter attempts by mode
                data = [a for a in attempts if a.mode == mode_key]
                if not data:
                    st.write(f"No data for {mode_label}.")
                    return

                # Metrics
                total = len(data)
                correct = sum(1 for a in data if a.is_correct)
                pct = (correct / total) * 100 if total > 0 else 0
                
                c1, c2, c3 = st.columns(3)
                c1.metric("Total Questions", total)
                c2.metric("Correct Answers", correct)
                c3.metric("Accuracy", f"{pct:.1f}%")
                
                st.divider()
                
                # AI Feedback Section
                if st.button(f"✨ Generate AI Feedback for {mode_label}", key=f"ai_{mode_key}"):
                    with st.spinner("Analyzing performance patterns..."):
                        # Prepare context for AI
                        math_attempts = [a for a in data if a.subject == 'MATH']
                        ela_attempts = [a for a in data if a.subject == 'ELA']
                        
                        # Get details of recent incorrect answers for context
                        incorrect_details = []
                        for a in data[:10]: # Look at last 10 attempts
                            if not a.is_correct:
                                q_text = "Question text unavailable"
                                if a.subject == 'MATH':
                                    q = db.query(MathQuestion).get(a.question_id)
                                    if q: q_text = q.question_text
                                elif a.subject == 'ELA':
                                    q = db.query(EnglishQuestion).get(a.question_id)
                                    if q: q_text = q.question_text
                                incorrect_details.append(f"- [{a.subject}] {q_text[:150]}...")
                        
                        context = f"Mode: {mode_label}\nTotal: {total}, Correct: {correct}, Accuracy: {pct:.1f}%\nMath Accuracy: {sum(1 for a in math_attempts if a.is_correct)}/{len(math_attempts)}\nEnglish Accuracy: {sum(1 for a in ela_attempts if a.is_correct)}/{len(ela_attempts)}\n\nRecent Incorrect Questions (Sample):\n{chr(10).join(incorrect_details)}"
                        prompt = f"Analyze this student's SAT practice performance based on the following data:\n{context}\n\nProvide structured feedback including:\n1. Overall Assessment\n2. Key Strengths\n3. Areas for Improvement (Focus)\n4. Specific advice for Reading/Writing and Math."
                        
                        st.markdown(model.generate_content(prompt).text)

            with tab1: render_analysis("Random Drill", "DRILL")
            with tab2: render_analysis("Full Test", "TEST")

    # --- ADMIN ---
    elif menu == "Admin":
        st.header("🛠️ Admin")
        tab1, tab2, tab3 = st.tabs(["Sync", "Users", "Add Question"])
        with tab1:
            if st.button("Sync the Questions to DB from JSON Source"):
                with st.spinner("Syncing..."): st.success(fetch_and_store_questions(db))
            cnt = db.query(PracticeTestLink.test_number).distinct().count()
            st.metric("Practice Tests Linked", cnt)
            
            st.divider()
            st.subheader("Question Distribution")
            try:
                m_count = db.query(MathQuestion).count()
                e_count = db.query(EnglishQuestion).count()
                stat_map = {"Math": m_count, "English": e_count}
                st.table(pd.DataFrame(list(stat_map.items()), columns=["Subject", "Count"]))
            except OperationalError:
                st.error("⚠️ Database schema mismatch detected. The database file is outdated.")
                if st.button("♻️ Fix Issue (Reset Database)"):
                    db.close()
                    engine.dispose()
                    if os.path.exists("sat_prep.db"):
                        os.remove("sat_prep.db")
                    st.session_state.clear()
                    st.rerun()
            
            st.divider()
            st.subheader("Danger Zone")
            if st.button("⚠️ Reset Database (Clear All Data)"):
                db.close()
                engine.dispose()
                if os.path.exists("sat_prep.db"):
                    os.remove("sat_prep.db")
                st.session_state.clear()
                st.rerun()

        with tab2:
            st.subheader("Create User")
            with st.form("new_user"):
                u = st.text_input("Username")
                p = st.text_input("Password", type="password")
                adm = st.checkbox("Admin?")
                if st.form_submit_button("Create"):
                    if not db.query(User).filter(User.username==u).first():
                        db.add(User(username=u, hashed_password=p, is_admin=adm))
                        db.commit()
                        st.success("Created")
                    else: st.error("Exists")
            
            st.divider()
            users = db.query(User).all()
            if users:
                data = [{"ID": u.id, "User": u.username, "Role": "Admin" if u.is_admin else "Student"} for u in users]
                st.dataframe(pd.DataFrame(data), use_container_width=True)

        with tab3:
            st.subheader("Add Manual Question")
            with st.form("add_q"):
                c1, c2 = st.columns(2)
                subj = c1.selectbox("Subject", ["Math", "English"])
                exam_val = c2.selectbox("Exam Type", ["SAT", "PSAT"])
                exam_enum_add = ExamType.SAT if exam_val == "SAT" else ExamType.PSAT
                
                q_txt = st.text_area("Question Text")
                pass_txt = st.text_area("Passage (Optional)")
                
                st.markdown("### Choices")
                cc1, cc2 = st.columns(2)
                a = cc1.text_input("A")
                b = cc2.text_input("B")
                c = cc1.text_input("C")
                d = cc2.text_input("D")
                
                cor = st.selectbox("Correct Answer", ["A", "B", "C", "D"])
                expl = st.text_area("Explanation")
                
                st.markdown("### Link to Test (Optional)")
                link = st.checkbox("Link to Practice Test")
                lc1, lc2 = st.columns(2)
                t_n = lc1.number_input("Test Number", min_value=1, value=1)
                m_n = lc2.selectbox("Module", [1, 2, 3, 4])
                
                if st.form_submit_button("Add Question"):
                    if not q_txt: st.error("Question text required")
                    else:
                        choices = {"A": a, "B": b, "C": c, "D": d}
                        sig = f"{q_txt}_{json.dumps(choices)}_{pass_txt}"
                        sid = hashlib.md5(sig.encode()).hexdigest()
                        
                        Model = MathQuestion if subj == "Math" else EnglishQuestion
                        if db.query(Model).filter(Model.source_id == sid).first(): st.error("Duplicate question.")
                        else:
                            # Handle Passage for Manual Add
                            kwargs = {"source_id": sid, "exam_type": exam_enum_add, "year": 2024, "question_text": q_txt, "choices_json": json.dumps(choices), "correct_answer": cor, "explanation": expl}
                            
                            if subj == "English":
                                if pass_txt:
                                    p = db.query(Passage).filter(Passage.text == pass_txt).first()
                                    if not p: p = Passage(text=pass_txt); db.add(p); db.flush()
                                    kwargs["passage_id"] = p.id
                            else:
                                kwargs["passage_text"] = pass_txt

                            new_q = Model(**kwargs)
                            db.add(new_q); db.commit(); db.refresh(new_q)
                            st.success(f"Added to {subj} (ID: {new_q.id})")
                            if link:
                                db.add(PracticeTestLink(test_number=t_n, module_number=m_n, question_source_id=str(new_q.id)))
                                db.commit()
                                st.success(f"Linked to Test {t_n}, Module {m_n}")

if __name__ == "__main__":
    if not st.session_state.get('authenticated'): login_page()
    else: main_app()
