# Phase 0: Setup and repo

**Done when:** a hello-world app runs. ✅

## What was built
- A Git repository, linked to GitHub (`origin`).
- `.gitignore`: keeps secrets (`.env`), the venv, cache files and `claude.md` out of Git.
- `.env.example`: a template listing settings with fake values.
- A Python 3.12 virtual environment (`.venv/`) and `requirements.txt`
  with pinned versions of `fastapi` and `uvicorn`.
- `app/main.py`: a FastAPI app with `GET /` (greeting) and `GET /health`.

## Key concepts
- **Git**: records snapshots (commits) of the project. History is permanent:
  a secret that was committed stays in history even after deletion, so it
  must be rotated (changed).
- **Local vs remote repo**: `git init` makes the local repo; GitHub holds a
  copy. `push` uploads commits.
- **Virtual environment**: a private Python and package folder per project,
  so projects cannot break each other. Activation lasts for one terminal.
- **requirements.txt**: the list that rebuilds the venv. Pinning (`==`)
  makes installs repeatable. Packages pull in their own dependencies, and
  each one is third-party code we trust (supply-chain risk).
- **Docker**: an image is a template; a container is a running copy.
  Compose starts several containers together. Used from Phase 2.
- **HTTP**: a client sends a request (method + path); the server returns a
  response (status code + body, usually JSON).
- **uvicorn vs FastAPI**: uvicorn is the server that speaks HTTP; FastAPI
  maps each path to a Python function.
- **Deny by default, in small form**: paths that were never registered
  return 404.
- **127.0.0.1**: "this computer only"; other machines cannot connect.

## Decisions
- Python 3.12.10 from python.org: the last 3.12 release with a Windows
  installer. A broken Anaconda install had registered a 3.12 whose
  `python.exe` was missing; installing a clean copy fixed it.
- Pinned exact versions instead of unpinned names, so builds repeat.
- Code lives in an `app/` package rather than loose files in the root,
  because the project will grow to many modules.
- FastAPI chosen over Flask for built-in data validation and async support.

## Problems met
- `py -3.12` failed with "file not found" (0x80070002): the launcher pointed
  to a deleted Anaconda Python. Lesson: verify a tool runs, not just that it
  is listed. Fix the first error first; later errors were knock-on effects.

## My notes
(Write your own explanation of Phase 0 here, in your own words.)
