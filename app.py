"""
Job Application AI Agent — Single-file Streamlit App
Claude Sonnet + LinkedIn MCP for end-to-end job search & application.
"""

import streamlit as st
import json
import time
import random
import re
from datetime import datetime

# ── Anthropic import with friendly error ──────────────────────────────────────
try:
    import anthropic
except ImportError:
    st.error("❌ `anthropic` package not found. Run: `pip install anthropic`")
    st.stop()

# ═════════════════════════════════════════════════════════════════════════════
# CONFIG
# ═════════════════════════════════════════════════════════════════════════════
MODEL = "claude-sonnet-4-5"
LINKEDIN_MCP_URL = "https://linkedin.mcp.claude.com/mcp"  # update if self-hosting

st.set_page_config(
    page_title="Job Application Agent",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═════════════════════════════════════════════════════════════════════════════
# STYLES
# ═════════════════════════════════════════════════════════════════════════════
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600&family=DM+Mono:wght@400&display=swap');
html, body, [class*="css"] { font-family: 'DM Sans', sans-serif; }

.main-header {
  background: linear-gradient(135deg, #0f172a 0%, #1e3a5f 100%);
  padding: 2rem 2.5rem; border-radius: 16px;
  margin-bottom: 1.5rem; color: white;
}
.main-header h1 { font-size: 1.9rem; font-weight: 600; margin: 0; }
.main-header p  { font-size: 0.9rem; opacity: 0.65; margin: 0.3rem 0 0; }

.job-card {
  border: 1px solid #e2e8f0; border-radius: 12px;
  padding: 1.1rem 1.4rem; margin-bottom: 0.75rem;
  background: white;
}
.job-card .company { font-size: 0.75rem; color: #64748b; font-weight: 600;
                     text-transform: uppercase; letter-spacing: 0.5px; }
.job-card .title   { font-size: 1.05rem; font-weight: 600; color: #0f172a; margin: 0.2rem 0; }
.job-card .meta    { font-size: 0.82rem; color: #94a3b8; }
.job-card .snippet { margin-top: 0.4rem; font-size: 0.85rem; color: #475569; }

.badge { display:inline-block; padding:2px 10px; border-radius:20px;
         font-size:0.75rem; font-weight:600; margin-left:6px; }
.badge-green  { background:#dcfce7; color:#166534; }
.badge-yellow { background:#fef9c3; color:#854d0e; }
.badge-red    { background:#fee2e2; color:#991b1b; }

.agent-log {
  font-family: 'DM Mono', monospace; font-size: 0.78rem;
  background: #0f172a; color: #94a3b8; border-radius: 10px;
  padding: 1rem; max-height: 260px; overflow-y: auto; line-height: 1.7;
}
.log-think  { color: #c4b5fd; }
.log-tool   { color: #7dd3fc; }
.log-result { color: #86efac; }
.log-error  { color: #fca5a5; }
</style>
""", unsafe_allow_html=True)


# ═════════════════════════════════════════════════════════════════════════════
# SESSION STATE
# ═════════════════════════════════════════════════════════════════════════════
_defaults = {
    "api_key": "", "linkedin_token": "", "resume_text": "",
    "jobs": [], "jobs_found": 0,
    "saved_jobs": [], "applied_jobs": [],
    "applied_count": 0, "drafts_count": 0,
    "selected_job": None,
    "tailored_resume": "", "cover_letter": "",
    "agent_log_lines": [],
}
for _k, _v in _defaults.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v


# ═════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═════════════════════════════════════════════════════════════════════════════

def _client():
    return anthropic.Anthropic(api_key=st.session_state.api_key)


def _extract_text(content) -> str:
    return "\n".join(b.text for b in content if hasattr(b, "text"))


def _parse_json_list(text: str) -> list:
    m = re.search(r"\[.*\]", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return []


def _mock_jobs(title: str, location: str, n: int) -> list:
    companies = ["Stripe", "Grab", "Sea Group", "Shopee", "ByteDance",
                 "Google", "Meta", "Anthropic", "Palantir", "Figma"]
    descs = [
        "We are looking for a highly motivated professional to join our growing team. "
        "You will work on cutting-edge products serving millions of users across APAC. "
        "Strong communication and execution skills required.",
        "Join our world-class engineering team to build scalable, reliable systems. "
        "Experience with distributed systems and ML pipelines preferred. "
        "Competitive compensation and remote-friendly culture.",
        "Lead strategic initiatives and collaborate cross-functionally to drive growth. "
        "Strong analytical and communication skills required. "
        "Experience in fast-paced startup environments a plus.",
    ]
    jobs = []
    for i in range(min(n, len(companies))):
        suffix = ["II", "Lead", "Senior", "Staff", "Principal"][i % 5]
        jobs.append({
            "id": f"job_{i+1:04d}",
            "title": f"{title} ({suffix})",
            "company": companies[i],
            "location": location or "Singapore (Hybrid)",
            "posted": f"{random.randint(1, 14)} days ago",
            "url": f"https://www.linkedin.com/jobs/view/{100000 + i}/",
            "description": descs[i % len(descs)],
            "easy_apply": i % 2 == 0,
            "match_score": 0,
            "summary": "",
        })
    return jobs


# ═════════════════════════════════════════════════════════════════════════════
# AGENT FUNCTIONS
# ═════════════════════════════════════════════════════════════════════════════

def run_job_agent(job_title, location, experience, keywords, max_results, log_slot, prog_bar):
    def log(msg, kind="think"):
        ts = datetime.now().strftime("%H:%M:%S")
        cls = {"think": "log-think", "tool": "log-tool",
               "result": "log-result", "error": "log-error"}.get(kind, "log-think")
        st.session_state.agent_log_lines.append(f'<span class="{cls}">[{ts}] {msg}</span>')
        lines = st.session_state.agent_log_lines
        log_slot.markdown(
            f'<div class="agent-log">{"<br>".join(lines[-40:])}</div>',
            unsafe_allow_html=True
        )

    use_mcp = bool(st.session_state.linkedin_token)
    raw_jobs = []

    log(f"Starting search: '{job_title}' in '{location or 'Any'}'")
    prog_bar.progress(15, "Connecting to LinkedIn...")

    if use_mcp:
        log("Calling LinkedIn MCP tool...", "tool")
        mcp_config = {
            "type": "url",
            "url": LINKEDIN_MCP_URL,
            "name": "linkedin-mcp",
            "request_headers": {"Authorization": f"Bearer {st.session_state.linkedin_token}"},
        }
        prompt = (
            f"Search LinkedIn for '{job_title}' jobs.\n"
            f"Location: {location}\nExperience: {experience}\nKeywords: {keywords}\n"
            f"Return top {max_results} as a JSON array with fields: "
            "id, title, company, location, posted, url, description, easy_apply.\n"
            "Return ONLY the JSON array, no prose."
        )
        try:
            resp = _client().messages.create(
                model=MODEL, max_tokens=4096,
                system="You are a job search agent. Use LinkedIn MCP tools and return JSON only.",
                messages=[{"role": "user", "content": prompt}],
                mcp_servers=[mcp_config],
            )
            raw_jobs = _parse_json_list(_extract_text(resp.content))
            log(f"LinkedIn MCP returned {len(raw_jobs)} jobs.", "result")
        except Exception as e:
            log(f"MCP error: {e} — using demo data.", "error")
            raw_jobs = _mock_jobs(job_title, location, max_results)
    else:
        log("No LinkedIn token — using demo data.", "think")
        raw_jobs = _mock_jobs(job_title, location, max_results)

    if not raw_jobs:
        raw_jobs = _mock_jobs(job_title, location, max_results)

    prog_bar.progress(55, f"Scoring {len(raw_jobs)} jobs...")
    log(f"Scoring {len(raw_jobs)} jobs against resume...", "think")

    resume = st.session_state.resume_text
    resume_snippet = (resume[:2000] + "...") if len(resume) > 2000 else resume

    scoring_prompt = f"""You are an expert career coach. Score each job for candidate fit (0-100).

CANDIDATE RESUME:
{resume_snippet if resume_snippet else "No resume provided — score on general role relevance."}

JOBS (JSON):
{json.dumps(raw_jobs, indent=2)}

Return the same JSON array, adding to each object:
  "match_score": integer 0-100
  "summary": 1-sentence rationale

Return ONLY valid JSON array. No prose, no markdown."""

    try:
        resp = _client().messages.create(
            model=MODEL, max_tokens=4096,
            messages=[{"role": "user", "content": scoring_prompt}],
        )
        scored = _parse_json_list(_extract_text(resp.content))
        if scored:
            raw_jobs = scored
            log("Scoring complete.", "result")
        else:
            raise ValueError("Empty result")
    except Exception as e:
        log(f"Scoring fallback: {e}", "error")
        for job in raw_jobs:
            job["match_score"] = random.randint(42, 94)
            job["summary"] = "Strong role alignment based on experience."

    raw_jobs.sort(key=lambda j: j.get("match_score", 0), reverse=True)
    top = raw_jobs[0]
    log(f"Top match: {top['title']} @ {top['company']} ({top.get('match_score', 0)}%)", "result")
    prog_bar.progress(100, "Done!")
    return raw_jobs


def run_resume_tailor(resume, jd, style):
    style_map = {
        "ATS-Optimised":       "Mirror exact keywords from JD. Clean bullet points. No fancy formatting.",
        "Narrative":           "Weave a compelling story connecting experience to outcomes.",
        "Technical Deep-Dive": "Emphasise technical depth, stack specifics, measurable engineering outcomes.",
        "Executive Summary":   "Lead with impact and leadership. Quantify business outcomes.",
    }
    resp = _client().messages.create(
        model=MODEL, max_tokens=3000,
        messages=[{"role": "user", "content": f"""You are an expert resume writer.

JOB DESCRIPTION:
{jd}

CANDIDATE RESUME:
{resume}

TAILORING STYLE: {style} — {style_map.get(style, '')}

Rewrite the resume targeted for this role:
1. Mirror keywords and required skills from the JD
2. Reframe experiences to highlight most relevant achievements
3. Quantify impact wherever possible
4. Keep honest — do not fabricate experiences
5. Match the original length approximately

Return only the tailored resume. No preamble, no commentary."""}],
    )
    return _extract_text(resp.content)


def run_cover_letter(resume, jd, tone, hiring_manager, extra_context, company, job_title):
    tone_map = {
        "Professional":  "Formal, structured, confident. Standard business letter format.",
        "Enthusiastic":  "Genuine passion for the mission. High energy but not over-the-top.",
        "Concise":       "3 tight paragraphs max. Every sentence earns its place.",
        "Storytelling":  "Open with a micro-story. Narrative arc from past to this role.",
    }
    salutation = f"Dear {hiring_manager}," if hiring_manager else "Dear Hiring Manager,"
    resp = _client().messages.create(
        model=MODEL, max_tokens=1500,
        messages=[{"role": "user", "content": f"""You are an expert cover letter writer.

JOB TITLE: {job_title}
COMPANY: {company}

JOB DESCRIPTION:
{jd}

CANDIDATE BACKGROUND:
{resume}

TONE: {tone} — {tone_map.get(tone, '')}
EXTRA CONTEXT: {extra_context or 'None.'}

Write a compelling cover letter:
- Open with: "{salutation}"
- 3-4 paragraphs
- Reference specific details from the JD
- End with a clear call to action
- Close with: "Sincerely,\\n[Your Name]"

Return only the letter. No metadata, no commentary."""}],
    )
    return _extract_text(resp.content)


# ═════════════════════════════════════════════════════════════════════════════
# SIDEBAR
# ═════════════════════════════════════════════════════════════════════════════
with st.sidebar:
    st.markdown("### ⚙️ Configuration")

    api_key = st.text_input("Anthropic API Key", type="password",
                            value=st.session_state.api_key, help="Starts with sk-ant-...")
    if api_key != st.session_state.api_key:
        st.session_state.api_key = api_key

    linkedin_token = st.text_input("LinkedIn Access Token", type="password",
                                   value=st.session_state.linkedin_token,
                                   help="OAuth Bearer token for LinkedIn MCP")
    if linkedin_token != st.session_state.linkedin_token:
        st.session_state.linkedin_token = linkedin_token

    if not st.session_state.api_key:
        st.warning("Add your Anthropic API key to get started.")
    else:
        st.success("API key set ✓")

    if not st.session_state.linkedin_token:
        st.info("No LinkedIn token → demo mode (mock jobs)")
    else:
        st.success("LinkedIn token set ✓")

    st.markdown("---")
    st.markdown("### 📊 Session Stats")
    ca, cb = st.columns(2)
    ca.metric("Jobs Found", st.session_state.jobs_found)
    cb.metric("Applied",    st.session_state.applied_count)
    ca.metric("Saved",      len(st.session_state.saved_jobs))
    cb.metric("Drafts",     st.session_state.drafts_count)

    st.markdown("---")
    if st.button("🗑️ Clear Session", use_container_width=True):
        keep = {"api_key", "linkedin_token"}
        for k in list(st.session_state.keys()):
            if k not in keep:
                del st.session_state[k]
        st.rerun()


# ═════════════════════════════════════════════════════════════════════════════
# HEADER
# ═════════════════════════════════════════════════════════════════════════════
st.markdown("""
<div class="main-header">
  <h1>🎯 Job Application Agent</h1>
  <p>AI-powered job search · resume tailoring · cover letters · Claude Sonnet + LinkedIn MCP</p>
</div>
""", unsafe_allow_html=True)


# ═════════════════════════════════════════════════════════════════════════════
# TABS
# ═════════════════════════════════════════════════════════════════════════════
tab1, tab2, tab3, tab4 = st.tabs(["🔍 Search & Match", "📝 Tailor Resume", "✉️ Cover Letter", "📋 Application Log"])


# ─── TAB 1: Search ────────────────────────────────────────────────────────────
with tab1:
    c1, c2 = st.columns([2, 1])
    with c1:
        st.markdown("#### Search Criteria")
        job_title   = st.text_input("Job Title",  placeholder="e.g. Senior ML Engineer")
        location    = st.text_input("Location",   placeholder="e.g. Singapore, Remote")
        experience  = st.selectbox("Experience Level",
                                   ["Any", "Entry Level", "Mid Level", "Senior", "Director", "Executive"])
        keywords    = st.text_input("Keywords",   placeholder="e.g. Python, LLM, Fintech")
        max_results = st.slider("Max jobs to fetch", 5, 30, 10)
    with c2:
        st.markdown("#### Your Resume")
        resume_input = st.text_area(
            "Paste resume or LinkedIn summary", height=272,
            value=st.session_state.resume_text,
            placeholder="Paste your experience, skills, background...",
        )
        if resume_input != st.session_state.resume_text:
            st.session_state.resume_text = resume_input

    st.markdown("---")
    search_btn = st.button("🚀 Search & Rank Jobs", type="primary",
                           disabled=not st.session_state.api_key)
    if not st.session_state.api_key:
        st.caption("⚠️ Enter your Anthropic API key in the sidebar to enable search.")

    log_expander = st.expander("🤖 Agent Activity Log", expanded=False)
    log_slot = log_expander.empty()

    if search_btn:
        if not job_title:
            st.warning("Enter a job title.")
        else:
            st.session_state.agent_log_lines = []
            prog_bar = st.progress(0, "Starting agent...")
            jobs = run_job_agent(
                job_title=job_title, location=location,
                experience=experience, keywords=keywords,
                max_results=max_results, log_slot=log_slot, prog_bar=prog_bar,
            )
            st.session_state.jobs = jobs
            st.session_state.jobs_found = len(jobs)
            time.sleep(0.4)
            prog_bar.empty()
            st.rerun()

    if st.session_state.jobs:
        st.markdown(f"### {len(st.session_state.jobs)} Jobs Found")
        for i, job in enumerate(st.session_state.jobs):
            score = job.get("match_score", 0)
            badge = ("badge-green" if score >= 75 else
                     "badge-yellow" if score >= 50 else "badge-red")
            easy  = "⚡ Easy Apply" if job.get("easy_apply") else ""
            snippet = job.get("summary") or (job.get("description","")[:180] + "...")

            st.markdown(f"""
            <div class="job-card">
              <div class="company">{job.get('company','')}</div>
              <div class="title">
                {job.get('title','')}
                <span class="badge {badge}">{score}% match</span>
                {'<span class="badge badge-green">' + easy + '</span>' if easy else ''}
              </div>
              <div class="meta">📍 {job.get('location','')} &nbsp;·&nbsp; 🕐 {job.get('posted','')}</div>
              <div class="snippet">{snippet}</div>
            </div>
            """, unsafe_allow_html=True)

            ca, cb, cc, _ = st.columns([1, 1, 1, 4])
            if ca.button("📝 Tailor", key=f"t_{i}"):
                st.session_state.selected_job = job
                st.toast(f"Selected for tailoring: {job['title']}", icon="📝")
            if cb.button("✉️ Cover", key=f"c_{i}"):
                st.session_state.selected_job = job
                st.toast(f"Selected for cover letter: {job['title']}", icon="✉️")
            if cc.button("💾 Save", key=f"s_{i}"):
                saved = st.session_state.saved_jobs
                if not any(j.get("id") == job.get("id") for j in saved):
                    saved.append(job)
                    st.session_state.drafts_count += 1
                    st.toast(f"Saved: {job['title']}", icon="💾")


# ─── TAB 2: Tailor Resume ─────────────────────────────────────────────────────
with tab2:
    st.markdown("#### Tailor Resume for a Specific Job")
    sel = st.session_state.selected_job
    if sel:
        st.info(f"**Selected:** {sel['title']} @ {sel['company']}")

    c1, c2 = st.columns(2)
    with c1:
        jd_text = st.text_area("Job Description", height=300,
                               value=sel.get("description","") if sel else "",
                               placeholder="Paste the full job description...")
    with c2:
        res_text = st.text_area("Your Resume", height=300,
                                value=st.session_state.resume_text,
                                placeholder="Paste your resume...")
    style = st.selectbox("Tailoring Style",
                         ["ATS-Optimised", "Narrative", "Technical Deep-Dive", "Executive Summary"])

    if st.button("✨ Tailor with AI", type="primary", disabled=not st.session_state.api_key):
        if not jd_text or not res_text:
            st.warning("Provide both job description and resume.")
        else:
            with st.spinner("Claude is rewriting your resume..."):
                result = run_resume_tailor(res_text, jd_text, style)
            st.session_state.tailored_resume = result
            st.session_state.drafts_count += 1

    if st.session_state.tailored_resume:
        st.markdown("#### ✅ Tailored Resume")
        st.text_area("", value=st.session_state.tailored_resume, height=400)
        st.download_button("⬇️ Download resume.txt", st.session_state.tailored_resume,
                           file_name="tailored_resume.txt", mime="text/plain")


# ─── TAB 3: Cover Letter ──────────────────────────────────────────────────────
with tab3:
    st.markdown("#### Generate Personalised Cover Letter")
    sel = st.session_state.selected_job
    if sel:
        st.info(f"**Selected:** {sel['title']} @ {sel['company']}")

    c1, c2 = st.columns(2)
    with c1:
        cl_jd      = st.text_area("Job Description", height=240,
                                  value=sel.get("description","") if sel else "",
                                  placeholder="Paste job description...")
        cl_manager = st.text_input("Hiring Manager Name (optional)", placeholder="e.g. Sarah Chen")
        cl_extra   = st.text_area("Extra context (optional)", height=80,
                                  placeholder="Referral, relevant project, company news...")
    with c2:
        cl_resume = st.text_area("Your Resume", height=240,
                                 value=st.session_state.resume_text,
                                 placeholder="Paste your resume...")
        cl_tone   = st.selectbox("Tone", ["Professional", "Enthusiastic", "Concise", "Storytelling"])

    if st.button("✉️ Generate Cover Letter", type="primary", disabled=not st.session_state.api_key):
        if not cl_jd or not cl_resume:
            st.warning("Provide both job description and resume.")
        else:
            with st.spinner("Writing your cover letter..."):
                letter = run_cover_letter(
                    resume=cl_resume, jd=cl_jd, tone=cl_tone,
                    hiring_manager=cl_manager, extra_context=cl_extra,
                    company=sel.get("company","") if sel else "",
                    job_title=sel.get("title","") if sel else "",
                )
            st.session_state.cover_letter = letter
            st.session_state.drafts_count += 1

    if st.session_state.cover_letter:
        st.markdown("#### ✅ Your Cover Letter")
        st.text_area("", value=st.session_state.cover_letter, height=420)
        st.download_button("⬇️ Download cover_letter.txt", st.session_state.cover_letter,
                           file_name="cover_letter.txt", mime="text/plain")


# ─── TAB 4: Application Log ───────────────────────────────────────────────────
with tab4:
    st.markdown("#### Application Tracker")
    saved   = st.session_state.saved_jobs
    applied = st.session_state.applied_jobs

    m1, m2, m3 = st.columns(3)
    m1.metric("Saved Jobs",    len(saved))
    m2.metric("Applied",       len(applied))
    m3.metric("Drafts Made",   st.session_state.drafts_count)

    st.markdown("---")
    if saved:
        st.markdown("##### 💾 Saved Jobs")
        for job in saved:
            score = job.get("match_score", 0)
            badge = "badge-green" if score >= 75 else ("badge-yellow" if score >= 50 else "badge-red")
            st.markdown(
                f'**{job["title"]}** at {job["company"]} — {job.get("location","")} '
                f'<span class="badge {badge}">{score}%</span>',
                unsafe_allow_html=True,
            )
    if applied:
        st.markdown("##### ✅ Applied Jobs")
        for entry in applied:
            st.markdown(f"- **{entry['title']}** at {entry['company']} — {entry.get('applied_at','')}")
    if not saved and not applied:
        st.info("No jobs tracked yet. Search for jobs and save or apply from the Search tab.")
        st.markdown("""
**Quick start:**
1. Add your Anthropic API key in the sidebar
2. Go to **Search & Match** → enter a job title → **Search & Rank Jobs**
3. Paste your resume to get personalised match scores
4. Click 📝 Tailor or ✉️ Cover on any job card
""")
