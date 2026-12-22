create-env:
	conda create -n medium_databricks_unity_ontology_agents python=3.12

activate-env:
	conda activate medium_databricks_unity_ontology_agents

install-dependencies:
	python3 -m pip install -e ".[dev]"
	pre-commit install

lint-code:
	isort .
	black .
	ruff check .

create-data:
	python3 -m run_scripts.create_data

create-ontology:
	python3 -m run_scripts.create_ontology

create-agents:
	python3 -m run_scripts.create_agents

provision: 
	create-data
	create-ontology
	create-agents

evaluate-sample:
	mkdir -p reports
	head -4 data/benchmark.csv > reports/mini.csv
	python3 -m run_scripts.evaluate_agents --cases reports/mini.csv --no-mlflow

evaluate:
	python3 -m run_scripts.evaluate_agents

evaluate-trials:
	python3 -m run_scripts.evaluate_agents --repetitions 3

test:
	python3 -m pytest .
