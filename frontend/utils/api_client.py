import requests

BASE_URL = "http://127.0.0.1:8010"


def ingest_repo(repo_url: str) -> dict:
    resp = requests.post(f"{BASE_URL}/repos/ingest", json={"repo_url": repo_url}, timeout=30)
    resp.raise_for_status()
    return resp.json()


def get_status(repo_id: str) -> dict:
    resp = requests.get(f"{BASE_URL}/repos/{repo_id}/status", timeout=10)
    resp.raise_for_status()
    return resp.json()


def delete_repo(repo_id: str) -> dict:
    resp = requests.delete(f"{BASE_URL}/repos/{repo_id}", timeout=30)
    resp.raise_for_status()
    return resp.json()


def ask_question(repo_id: str, question: str) -> dict:
    resp = requests.post(
        f"{BASE_URL}/query",
        json={"repo_id": repo_id, "question": question},
        timeout=180,
    )
    resp.raise_for_status()
    return resp.json()
