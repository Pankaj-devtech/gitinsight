import streamlit as st

from utils.api_client import ask_question, get_status, ingest_repo

st.set_page_config(page_title="GitInsight", page_icon=":material/travel_explore:", layout="centered")

st.markdown(
    "<style>#MainMenu {visibility: hidden;} footer {visibility: hidden;}</style>",
    unsafe_allow_html=True,
)

if "repo_id" not in st.session_state:
    st.session_state.repo_id = None
if "repo_status" not in st.session_state:
    st.session_state.repo_status = None
if "status_error" not in st.session_state:
    st.session_state.status_error = None
if "messages" not in st.session_state:
    st.session_state.messages = []

EXAMPLE_QUESTIONS = [
    ("book_2", "What does this project do?"),
    ("hub", "Explain the architecture"),
    ("code", "Which file handles authentication?"),
    ("database", "Where is the database used?"),
]


def start_ingestion(repo_url: str) -> None:
    result = ingest_repo(repo_url)
    st.session_state.repo_id = result["repo_id"]
    st.session_state.repo_status = result["status"]
    st.session_state.messages = []


def refresh_status() -> None:
    if st.session_state.repo_id:
        info = get_status(st.session_state.repo_id)
        st.session_state.repo_status = info["status"]
        st.session_state.status_error = info.get("error")


def ask(question: str) -> None:
    st.session_state.messages.append({"role": "user", "content": question, "sources": None})
    with st.spinner("Thinking..."):
        result = ask_question(st.session_state.repo_id, question)
    st.session_state.messages.append(
        {"role": "assistant", "content": result["answer"], "sources": result["sources"]}
    )


with st.sidebar:
    st.markdown("### :material/travel_explore: GitInsight")
    st.caption("AI-powered GitHub repository assistant")
    st.divider()
    if st.session_state.repo_status == "ready":
        st.success("Ready", icon=":material/check_circle:")
    elif st.session_state.repo_status in ("pending", "indexing"):
        st.info("Indexing repository...", icon=":material/hourglass_top:")
    elif st.session_state.repo_status == "failed":
        st.error(f"Failed: {st.session_state.status_error}", icon=":material/error:")
    else:
        st.caption("No repository indexed yet.")
    st.divider()
    st.caption(":material/bolt: Powered by Ollama + Llama 3.2")


if st.session_state.repo_status != "ready":
    st.markdown("<h1 style='text-align:center;'>Welcome to GitInsight</h1>", unsafe_allow_html=True)
    st.markdown(
        "<p style='text-align:center; color:var(--text-secondary);'>Ask. Explore. Understand.</p>",
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        repo_url = st.text_input(
            "GitHub repository URL",
            placeholder="https://github.com/owner/repository",
            icon=":material/link:",
        )
        if st.button("Index repository", type="primary", icon=":material/rocket_launch:", use_container_width=True):
            if repo_url:
                start_ingestion(repo_url)
                st.rerun()
        st.caption(":material/verified_user: We only access public repositories.")

    if st.session_state.repo_status in ("pending", "indexing"):
        st.info("Indexing in progress — this can take a few minutes for larger repos.")
        if st.button("Check status", icon=":material/refresh:"):
            refresh_status()
            st.rerun()

    st.markdown("#### Try asking")
    cols = st.columns(4)
    for col, (icon, question) in zip(cols, EXAMPLE_QUESTIONS):
        with col:
            st.button(
                question,
                icon=f":material/{icon}:",
                use_container_width=True,
                disabled=True,
                help="Index a repository first",
                key=f"disabled_{question}",
            )

else:
    top_l, top_r = st.columns([4, 1])
    with top_l:
        st.markdown("### GitInsight")
    with top_r:
        if st.button("Clear chat", icon=":material/delete_sweep:"):
            st.session_state.messages = []
            st.rerun()

    st.markdown("#### Try asking")
    cols = st.columns(4)
    for col, (icon, question) in zip(cols, EXAMPLE_QUESTIONS):
        with col:
            if st.button(question, icon=f":material/{icon}:", use_container_width=True, key=f"ex_{question}"):
                ask(question)
                st.rerun()

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])
            if msg["sources"]:
                with st.expander(f"Sources ({len(msg['sources'])} files)"):
                    for s in msg["sources"]:
                        st.code(s, language=None)

    if question := st.chat_input("Ask a question about this repository..."):
        ask(question)
        st.rerun()

    st.caption(":material/info: Answers are generated using AI and may not always be perfect.")
