# Setup deps
setup:
	pip install python-dotenv

setup-poetry:
	pip install poetry==1.5.1
	poetry install

run-poetry:
	poetry run mypy .

local-install:
	pip install .

test:
	pytest -v