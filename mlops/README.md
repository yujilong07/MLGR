# MLOps-пайплайн MLGR (Kubeflow + ArgoCD + deployKF)

Практичний проєкт № 3 «Створення ML Ops pipeline», рівень 90–95 балів.

## Що робить пайплайн і до чого тут MLGR

Коли користувач MLGR завантажує свою методичку, програма має сказати про **кожну** вказівку, що з нею робиться:

| Статус | Що означає |
|---|---|
| `applied` | MLGR виконує сам |
| `check` | MLGR перевіряє текст і попереджає |
| `student` | залежить від студента |
| `manual` | вручну у Word |
| `info` | не вимога |

Зараз це робить LLM (Groq). Безкоштовної квоти вистачає лише на кілька методичок на день.

Пайплайн навчає невелику модель робити те саме:

- **Дані:** 517 вказівок із 5 методичок ХНУРЕ з бібліотеки MLGR. Їхні статуси розставлені вручну.
- **Модель:** TF-IDF (символьні й словесні n-грами) + логістична регресія.
- **Результат:** accuracy ≈ 0,85 на відкладених 25 % вказівок.

```
load-data ──► train-model ──► evaluate-model ──► predict
  CSV з Git     TF-IDF + LR     метрики, матриця    статус для речень
                                помилок; поріг      нової методички
                                якості (≥ 0,6)
```

| Файл | Що це |
|---|---|
| `data/export_dataset.py` | вивантажує вказівки з `backend/app/services/profile_library*.py` у `data/instructions.csv` |
| `pipeline/pipeline.py` | пайплайн Kubeflow (KFP SDK v2): 4 компоненти |
| `pipeline/mlgr_pipeline.yaml` | скомпільований пайплайн, його завантажують у Kubeflow |
| `argocd/bootstrap.yaml` | єдиний застосунок ArgoCD, який застосовують вручну; він стежить за `argocd/apps` у Git |
| `argocd/apps/deploykf-app-of-apps.yaml` | app-of-apps deployKF; **values задано в самому маніфесті** |
| `scripts/evidence.sh` | виводить для звіту всі поди, запущені поди, запущені контейнери та логи запуску |

---

## 0. Підготовка машини (Arch Linux)

> **Команди виконуйте у звичайному терміналі (Konsole / GNOME Terminal), а не у вбудованому терміналі VS Code.** VS Code встановлено як Flatpak. Його термінал працює в «пісочниці», де немає `sudo`, `pacman` і Docker.

**Ресурси.**

- deployKF рекомендує 4 CPU, 16 ГБ RAM і 64 ГБ диска.
- На вашому ноутбуці 8 CPU і 15 ГБ RAM, тому в маніфесті вимкнено Katib, Notebooks, Tensorboards і Training Operator.
- Перед запуском закрийте браузер з багатьма вкладками й інші важкі програми.
- **Диск:** звільніть щонайменше 40 ГБ на розділі з `/var/lib/docker`. Зараз вільно лише ~9 ГБ, а образів Kubeflow ~15–25 ГБ.

```bash
# Docker, jq, git
sudo pacman -Syu --needed docker jq git
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"      # потім вийти з сеансу й увійти знову (або: newgrp docker)
docker version

# kubectl (1.29 — сумісний з k3s 1.28 кластерів нижче)
curl -LO "https://dl.k8s.io/release/v1.29.15/bin/linux/amd64/kubectl"
sudo install -m 0755 kubectl /usr/local/bin/kubectl && rm kubectl
kubectl version --client

# k3d (k3s у Docker)
curl -fsSL https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | TAG=v5.9.0 bash
k3d version

# ArgoCD CLI (потрібна для скрипта синхронізації deployKF; версія = версії ArgoCD у кластері)
curl -fL -o argocd "https://github.com/argoproj/argo-cd/releases/download/v2.10.11/argocd-linux-amd64"
sudo install -m 0755 argocd /usr/local/bin/argocd && rm argocd
argocd version --client

# Ліміти inotify (інакше "too many open files")
printf 'fs.inotify.max_user_instances = 1280\nfs.inotify.max_user_watches = 655360\n' | sudo tee /etc/sysctl.d/99-kubeflow.conf
sudo sysctl --system

# Модулі ядра для Istio (помилки «not found» для окремих модулів можна ігнорувати)
sudo modprobe -a br_netfilter nf_nat xt_REDIRECT xt_owner iptable_nat iptable_mangle iptable_filter
```

Python для компіляції пайплайна (необов'язково: готовий `mlgr_pipeline.yaml` уже в репозиторії):

```bash
cd ~/Документи/vscodeproj/python/MLGR
python -m venv ~/kfp-venv && ~/kfp-venv/bin/pip install "kfp==2.10.1" "scikit-learn==1.5.2"
~/kfp-venv/bin/python mlops/pipeline/pipeline.py          # -> mlops/pipeline/mlgr_pipeline.yaml
```

---

## 1. Середній рівень (75–89): Kubeflow Pipelines на k3s + пайплайн

### 1.1. Кластер k3s (k3d) і Kubeflow Pipelines

```bash
k3d cluster create kfp --image "rancher/k3s:v1.28.8-k3s1"
kubectl config current-context            # k3d-kfp
kubectl get nodes

export PIPELINE_VERSION=2.5.0
kubectl apply -k "github.com/kubeflow/pipelines/manifests/kustomize/cluster-scoped-resources?ref=$PIPELINE_VERSION"
kubectl wait --for condition=established --timeout=60s crd/applications.app.k8s.io
kubectl apply -k "github.com/kubeflow/pipelines/manifests/kustomize/env/dev?ref=$PIPELINE_VERSION"

# зачекати, поки всі поди стануть Running (5–15 хв: тягнуться образи)
kubectl get pods -n kubeflow -w
```

> Це офіційне встановлення Kubeflow Pipelines (компонент Kubeflow) без зайвих частин. Методичка дозволяє «виключити компоненти, щоб розмістити Kubeflow у 4–8 ГБ пам'яті».

### 1.2. Інтерфейс і запуск пайплайна

```bash
kubectl port-forward -n kubeflow svc/ml-pipeline-ui 8080:80
```

1. Відкрити http://localhost:8080.
2. **Pipelines → Upload pipeline** → файл `mlops/pipeline/mlgr_pipeline.yaml`, назва `mlgr-instruction-status`.
3. **Create run** → Experiment `Default` → параметри лишити як є → **Start**.
4. Відкрити запуск: граф із 4 кроків має стати зеленим. Скріни для звіту:
   - граф;
   - вкладка **Logs** кожного кроку;
   - у `evaluate-model` → **Visualizations**: метрики й матриця помилок;
   - у `predict` → логи з прогнозами.

### 1.3. Логи й інформація для звіту (kubectl)

```bash
kubectl get workflows -n kubeflow                         # ім'я запуску, напр. mlgr-instruction-status-abcde
bash mlops/scripts/evidence.sh kubeflow mlgr-instruction-status-abcde > evidence-kfp.txt
docker exec k3d-kfp-server-0 crictl ps                    # запущені контейнери на вузлі (containerd)
```

### 1.4. Зупинити кластер (щоб звільнити RAM для deployKF)

```bash
k3d cluster stop kfp          # або: k3d cluster delete kfp (звільнить і диск)
```

---

## 2. Високий рівень (90–95): окремий кластер k3d + ArgoCD + deployKF

### 2.1. Кластер і ArgoCD з плагіном deployKF

```bash
k3d cluster create "deploykf" --image "rancher/k3s:v1.28.8-k3s1"
kubectl config current-context            # k3d-deploykf

git clone -b main https://github.com/deployKF/deployKF.git ~/deploykf
bash ~/deploykf/argocd-plugin/install_argocd.sh
kubectl get pods -n argocd -w             # усі Running
```

Інтерфейс ArgoCD (в окремому терміналі):

```bash
kubectl port-forward -n argocd svc/argocd-server 8090:https
# логін: admin, пароль:
echo $(kubectl -n argocd get secret/argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d)
```

Відкрити https://localhost:8090 (сертифікат самопідписаний: «Все одно перейти»).

### 2.2. Kubeflow через app-of-apps (GitOps з цього репозиторію)

```bash
cd ~/Документи/vscodeproj/python/MLGR
kubectl apply -f mlops/argocd/bootstrap.yaml
```

1. В ArgoCD з'явиться `mlgr-bootstrap` зі статусом **OutOfSync**. Натиснути **Sync → Synchronize**.
2. Він створить `deploykf-app-of-apps` з values із Git.
3. Далі всі застосунки deployKF треба синхронізувати в правильному порядку. Для цього є офіційний скрипт:

```bash
curl -fL -o ~/sync_argocd_apps.sh "https://raw.githubusercontent.com/deployKF/deployKF/main/scripts/sync_argocd_apps.sh"
bash ~/sync_argocd_apps.sh                # 5–20 хв; якщо обірвався — просто запустити ще раз
kubectl get pods -A                       # усі Running / Completed
```

> Не синхронізуйте вручну всі застосунки одразу: deployKF вимагає порядку (cert-manager → istio → auth → … → pipelines).

### 2.3. Дашборд Kubeflow

Додати в кінець `/etc/hosts`:

```bash
sudo tee -a /etc/hosts <<'EOF'
127.0.0.1 deploykf.example.com
127.0.0.1 argo-server.deploykf.example.com
127.0.0.1 minio-api.deploykf.example.com
127.0.0.1 minio-console.deploykf.example.com
EOF
```

```bash
kubectl port-forward -n deploykf-istio-gateway svc/deploykf-gateway 8080:http 8443:https
```

Відкрити **https://deploykf.example.com:8443/** (не `localhost`!) → логін `user1@example.com` / `user1`. Простір імен угорі: **team-1**.

Далі все як у 1.2:

1. **Pipelines → Upload pipeline** → `mlgr_pipeline.yaml`.
2. **Create run** → Start.
3. Зробити скріни.

```bash
kubectl get workflows -n team-1
bash mlops/scripts/evidence.sh team-1 <ім'я-workflow> > evidence-deploykf.txt
docker exec k3d-deploykf-server-0 crictl ps
```

### 2.4. Зміна конфігурації через ArgoCD (OutOfSync → Synced) — для захисту

Додати новий профіль Kubeflow `mlgr` (новий namespace для команди MLGR). У файлі `mlops/argocd/apps/deploykf-app-of-apps.yaml` у списку `profiles` дописати:

```yaml
                  - name: mlgr
                    members:
                      - group: team-1
                        access:
                          role: edit
                          notebooksAccess: false
```

```bash
git add mlops/argocd/apps/deploykf-app-of-apps.yaml
git commit -m "MLOps: profile mlgr"
git push origin develop
```

1. В ArgoCD натиснути **Refresh** на `mlgr-bootstrap` (або почекати до 3 хв): статус **OutOfSync**, у **Diff** видно новий профіль.
2. **Sync** → `mlgr-bootstrap` **Synced**. Тепер `deploykf-app-of-apps` стає **OutOfSync**.
3. Запустити `bash ~/sync_argocd_apps.sh` (або вручну Sync у UI: спочатку `deploykf-app-of-apps`, потім `dkf-core--deploykf-profiles-generator` і застосунки, що стали OutOfSync). Усе **Synced / Healthy**.
4. Перевірити:

```bash
kubectl get profiles
kubectl get ns mlgr
```

У дашборді в списку просторів імен з'явиться `mlgr`.

5. Запустити пайплайн ще раз (у `team-1` або в `mlgr`), щоб показати, що Kubeflow після зміни працює.

Скасувати зміну: `git revert` + push + знову Sync.

---

## 3. Що покласти у звіт (Етап 3)

| Пункт методички | Що показати |
|---|---|
| 11. Конфігурування й запуск інструментів | команди з розділів 0, 1.1, 2.1–2.3 і скріни: `docker version`, `k3d cluster list`, `kubectl get nodes`, ArgoCD UI, дашборд Kubeflow |
| 12. Розгортання ML Ops pipeline | граф пайплайна, параметри запуску, логи кожного кроку, метрики й матриця помилок, прогноз; `evidence-*.txt` |
| 13. Автоматичне розгортання (CI/CD/CT) | `bootstrap.yaml` → app-of-apps → застосунки deployKF; скріни OutOfSync → Synced; diff у ArgoCD; коміт у GitHub |
| 14. Лістинги YAML | `argocd/bootstrap.yaml`, `argocd/apps/deploykf-app-of-apps.yaml`, `pipeline/mlgr_pipeline.yaml` (або `pipeline.py` + фрагмент YAML) |
| Посилання на GitHub | https://github.com/yujilong07/MLGR/tree/develop/mlops |

Звіт можна оформити в самому MLGR (лабораторна, лістинги коду, рисунки) і завантажити PDF як `ПІБ_група_ЛР_3.pdf`.

---

## 4. Прибирання

```bash
k3d cluster delete deploykf
k3d cluster delete kfp
docker system prune -a          # видалить усі невикористані образи (звільнить десятки ГБ)
```

## 5. Якщо щось пішло не так

| Симптом | Що робити |
|---|---|
| Поди `Pending`, `Evicted`, `OOMKilled` | бракує RAM/диска. Закрити програми, звільнити диск. `kubectl describe pod <под> -n <ns>` |
| `ImagePullBackOff` | немає інтернету або закінчився ліміт Docker Hub. Почекати й `kubectl delete pod <под> -n <ns>` |
| `too many open files` | ліміти inotify з розділу 0 |
| Поди istio `Init:CrashLoopBackOff` | модулі ядра з розділу 0. `sudo modprobe ...`, потім `kubectl delete pod` |
| Скрипт синхронізації впав | запустити ще раз: він продовжує з місця зупинки. Потрібен argocd CLI ≥ 2.10 |
| Браузер не відкриває дашборд | перезапустити `port-forward`. Адреса саме `https://deploykf.example.com:8443` |
| Крок пайплайна завис на `pip install` | у кластера немає інтернету. Перевірити `kubectl logs <под> -c main -n <ns>` |
