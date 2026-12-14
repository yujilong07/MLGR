"""Kubeflow Pipeline of MLGR: a model that gives a methodology sentence its status.

When a user uploads a methodology (методичка), MLGR has to say for EVERY instruction what it does
about it: applied (MLGR does it), check (MLGR checks the text), student (up to the student),
manual (by hand in Word), info (not a requirement). Now the Groq LLM does it, and its free quota
allows only a couple of methodologies a day. This pipeline trains a small classifier on the
517 instructions labelled by hand in the MLGR library (mlops/data/instructions.csv):

    load-data -> train-model -> evaluate-model (quality gate) -> predict

Compile:  python pipeline.py          -> mlgr_pipeline.yaml (upload it in the Kubeflow UI)
Requires: pip install "kfp==2.10.1"
"""
from kfp import compiler, dsl
from kfp.dsl import Artifact, ClassificationMetrics, Dataset, Input, Metrics, Model, Output

BASE_IMAGE = "python:3.12-slim"
PACKAGES = ["scikit-learn==1.5.2"]
DATA_URL = "https://raw.githubusercontent.com/yujilong07/MLGR/develop/mlops/data/instructions.csv"
# sentences of a "new" methodology, not in the training set
SENTENCES = [
    "Поля сторінки: ліве – 30 мм, праве – 10 мм, верхнє та нижнє – 20 мм.",
    "Тему роботи студент обирає самостійно та погоджує її з керівником.",
    "Між числом і позначенням одиниці фізичної величини ставлять пробіл.",
    "Методичні вказівки розроблено відповідно до Положення про організацію освітнього процесу.",
    "Номер сторінки проставляють у правому верхньому куті без крапки.",
]


@dsl.component(base_image=BASE_IMAGE)
def load_data(url: str, data: Output[Dataset]) -> int:
    """Downloads the labelled instructions and checks them: a text and a known status in every row."""
    import collections
    import csv
    import io
    import urllib.request

    statuses = {"applied", "check", "student", "manual", "info"}
    with urllib.request.urlopen(url, timeout=60) as response:
        raw = response.read().decode("utf-8")
    rows = [r for r in csv.DictReader(io.StringIO(raw)) if r.get("text", "").strip()]
    bad = [r for r in rows if r.get("status") not in statuses]
    if not rows or bad:
        raise ValueError(f"Invalid dataset: {len(rows)} rows, {len(bad)} with an unknown status")
    with open(data.path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["text", "status"])
        writer.writeheader()
        writer.writerows({"text": r["text"], "status": r["status"]} for r in rows)
    counts = collections.Counter(r["status"] for r in rows)
    print(f"Loaded {len(rows)} instructions from {url}")
    for status, n in counts.most_common():
        print(f"  {status:8} {n}")
    data.metadata.update({"rows": len(rows), **{f"n_{k}": v for k, v in counts.items()}})
    return len(rows)


@dsl.component(base_image=BASE_IMAGE, packages_to_install=PACKAGES)
def train_model(data: Input[Dataset], test_size: float, seed: int,
                model: Output[Model], test_data: Output[Dataset]):
    """TF-IDF (characters and words) + logistic regression; a stratified part is kept for the test."""
    import csv
    import pickle

    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import make_pipeline, make_union

    with open(data.path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    texts, labels = [r["text"] for r in rows], [r["status"] for r in rows]
    x_train, x_test, y_train, y_test = train_test_split(
        texts, labels, test_size=test_size, random_state=seed, stratify=labels)

    classifier = make_pipeline(
        make_union(TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2),
                   TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
        LogisticRegression(max_iter=3000, class_weight="balanced", C=10.0))
    classifier.fit(x_train, y_train)

    with open(model.path, "wb") as f:
        pickle.dump(classifier, f)
    with open(test_data.path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["text", "status"])
        writer.writerows(zip(x_test, y_test))
    model.metadata.update({"framework": "scikit-learn", "algorithm": "TF-IDF + LogisticRegression",
                           "train_rows": len(x_train), "classes": sorted(set(labels))})
    print(f"Trained on {len(x_train)} instructions, {len(x_test)} kept for the test")


@dsl.component(base_image=BASE_IMAGE, packages_to_install=PACKAGES)
def evaluate_model(model: Input[Model], test_data: Input[Dataset], min_accuracy: float,
                   metrics: Output[Metrics], confusion: Output[ClassificationMetrics]) -> float:
    """Accuracy and macro F1 on the test part; a model below min_accuracy stops the pipeline."""
    import csv
    import pickle

    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

    with open(model.path, "rb") as f:
        classifier = pickle.load(f)
    with open(test_data.path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    truth = [r["status"] for r in rows]
    predicted = list(classifier.predict([r["text"] for r in rows]))

    accuracy = float(accuracy_score(truth, predicted))
    f1 = float(f1_score(truth, predicted, average="macro"))
    metrics.log_metric("accuracy", round(accuracy, 4))
    metrics.log_metric("f1_macro", round(f1, 4))
    metrics.log_metric("test_rows", len(rows))
    classes = sorted(set(truth) | set(predicted))
    confusion.log_confusion_matrix(classes, confusion_matrix(truth, predicted, labels=classes).tolist())
    print(classification_report(truth, predicted, zero_division=0))
    print(f"accuracy = {accuracy:.3f}, macro F1 = {f1:.3f}, threshold = {min_accuracy}")
    if accuracy < min_accuracy:
        raise RuntimeError(f"Quality gate: accuracy {accuracy:.3f} < {min_accuracy}, the model is not used")
    return accuracy


@dsl.component(base_image=BASE_IMAGE, packages_to_install=PACKAGES)
def predict(model: Input[Model], sentences: list, predictions: Output[Artifact]):
    """The prediction: a status for each sentence of a new methodology, with its probability."""
    import json
    import pickle

    with open(model.path, "rb") as f:
        classifier = pickle.load(f)
    result = []
    for sentence, probabilities in zip(sentences, classifier.predict_proba(sentences)):
        best = max(range(len(probabilities)), key=lambda i: probabilities[i])
        result.append({"sentence": sentence, "status": str(classifier.classes_[best]),
                       "probability": round(float(probabilities[best]), 3)})
        print(f"[{result[-1]['status']:7} {result[-1]['probability']:.2f}] {sentence}")
    with open(predictions.path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)


@dsl.pipeline(name="mlgr-instruction-status",
              description="MLGR: trains a classifier of methodology instructions and predicts their status")
def mlgr_pipeline(data_url: str = DATA_URL, test_size: float = 0.25, seed: int = 42,
                  min_accuracy: float = 0.6, sentences: list = SENTENCES):
    data = load_data(url=data_url)
    data.set_caching_options(False)  # the dataset in the repository may have changed
    trained = train_model(data=data.outputs["data"], test_size=test_size, seed=seed)
    evaluated = evaluate_model(model=trained.outputs["model"], test_data=trained.outputs["test_data"],
                               min_accuracy=min_accuracy)
    prediction = predict(model=trained.outputs["model"], sentences=sentences)
    prediction.after(evaluated)  # only a model that passed the quality gate predicts
    for task in (data, trained, evaluated, prediction):
        task.set_cpu_request("100m").set_memory_request("256M").set_memory_limit("1G")


if __name__ == "__main__":
    from pathlib import Path

    out = Path(__file__).resolve().parent / "mlgr_pipeline.yaml"
    compiler.Compiler().compile(mlgr_pipeline, str(out))
    print(f"Compiled -> {out}")
