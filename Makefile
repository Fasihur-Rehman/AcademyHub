ifeq ($(OS),Windows_NT)
    PYTHON = .venv/Scripts/python.exe
    PIP = .venv/Scripts/pip.exe
else
    PYTHON = .venv/bin/python
    PIP = .venv/bin/pip
endif

.PHONY: install run seed test

install:
	python -m venv .venv
	$(PIP) install -r requirements.txt

run:
	$(PYTHON) run.py

seed:
	$(PYTHON) seed.py

test:
	$(PYTHON) -m pytest
