# Computer bundle spec sorter

`data/computer_systems_facts.json` is a plain list of 60 atomic, one-line computer-bundle specifications. It has no labels or grouping. `data/computer_systems_taxonomy.json` separately defines fixed choices at three levels: category, subcategory, and attribute label. For example, a processor fact can be placed at `hardware → processing → cpu_model`.

The classifier sends each line through three System One decision steps: choose a top-level category, choose a subcategory within it, then choose one fixed attribute label. It supports Ollama models, Gemini Decision (cloud), and local MediaPipe `.litertlm` models such as the bundled EmbeddingGemma 2 file. The output nests each unchanged source string under those three keys. The model chooses labels from supplied options; it does not invent labels, extract values, or rewrite the fact.

Ollama's `systemone` decision models choose from supplied options; they do not generate category names or structure fact contents. This workflow tests assigning unclassified atomic facts to the supplied taxonomy, including a finer fixed attribute label for each fact.

`data/computer_systems_structured.json` is the hand-labeled reference at all three levels. `results/results_laya.json` is an earlier two-level Laya run and retains its original schema for reference; rerun the classifier with the current taxonomy to produce comparable three-level output.

`model_names.py` documents the model names and links for the models that happened to be installed in the original development environment. Update its entries to match the models installed in your own environment as needed; unknown model keys still display under their raw names.

## Requirements

- Python 3.10 or newer
- For Ollama: Ollama installed and running, plus the current Python package
- For Gemini: `google-genai` and `GEMINI_API_KEY`
- For `.litertlm` files: MediaPipe 1.x with `mp.tasks.decision`

```powershell
python -m pip install --upgrade ollama
ollama pull YOUR_DECISION_MODEL
```

Cloud and local-file backends are optional:

```powershell
python -m pip install --upgrade google-genai
$env:GEMINI_API_KEY = "your-key"
```

Use `--model gemini-decision-1` for Gemini. Use `--model .\embeddinggemma-2-740m.litertlm` for the bundled local model (install a MediaPipe 1.x build that includes DecisionMaker). You can also select either option in the GUI; **Refresh models** adds Gemini and local `.litertlm` files to the Ollama model list.

In the GUI, **Test all models (v3)** runs the bundled computer-facts benchmark against installed Ollama candidates, Gemini Decision 1, and each `.litertlm` file in `MEDIAPIPE_MODEL_DIR` (or beside the scripts). Version 3 narrows the revised taxonomy boundaries: dedicated graphics video connectors and storage buses stay with their hardware subcategories, while general-purpose peripheral ports remain under connectivity; intrinsic component specifications stay under hardware. EmbeddingGemma Ollama entries are excluded; EmbeddingGemma is benchmarked through its local MediaPipe `.litertlm` asset. Runs are sequential to limit concurrent model use. Each successful result is saved as `results/results_v3_<model>.json`; local model results use the asset filename rather than its full path. An existing v3 file is skipped. Increase `TEST_VERSION` in `benchmark_models.py` when the test data or evaluation criteria change. The comparison HTML is regenerated automatically after each run: it shows detailed results for the selected version and a weighted-score comparison between the earliest and latest versions for models with results in both. Ollama lists installed models but does not expose a capability-list API for System One, so other non-decision models are attempted and reported as failures.

## Run

Replace `YOUR_INSTALLED_MODEL` with an Ollama model shown by `ollama list`, `gemini-decision-1`, or a `.litertlm` file path:

```powershell
python structure_data.py data/computer_systems_facts.json --taxonomy data/computer_systems_taxonomy.json --model YOUR_INSTALLED_MODEL --out data/computer_systems_structured.json
```

Launch the desktop interface with:

```powershell
python structure_gui.py
```

The comparison is published on GitHub Pages at <https://BrandonBahret.github.io/StructuringDataWithDecisionModels-Test/model_comparison.html>.
