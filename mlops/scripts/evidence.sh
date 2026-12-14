#!/usr/bin/env bash
# What the report needs from kubectl: all pods, running pods, running containers, and the logs
# of a pipeline run.
#   bash mlops/scripts/evidence.sh                       # the cluster only
#   bash mlops/scripts/evidence.sh team-1 <workflow>     # + the logs of a run (kubectl get workflows -n team-1)
set -u
NS="${1:-}"
WF="${2:-}"

section() { printf '\n========== %s ==========\n' "$1"; }

section "Контекст і вузли"
kubectl config current-context
kubectl get nodes -o wide

section "Усі поди (kubectl get pods -A)"
kubectl get pods -A -o wide

section "Запущені поди (status.phase=Running)"
kubectl get pods -A --field-selector=status.phase=Running

section "Запущені контейнери (state.running)"
kubectl get pods -A --field-selector=status.phase=Running -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.metadata.name}{"\t"}{range .status.containerStatuses[?(@.state.running)]}{.name}{","}{end}{"\n"}{end}' \
  | sed 's/,$//' | column -t -s $'\t'

section "Сервіси"
kubectl get svc -A

if [ -n "$NS" ]; then
  section "Запуски пайплайнів (Argo Workflows) у $NS"
  kubectl get workflows -n "$NS"
  if [ -n "$WF" ]; then
    section "Поди запуску $WF"
    kubectl get pods -n "$NS" -l "workflows.argoproj.io/workflow=$WF" -o wide
    section "Логи кроків (контейнер main)"
    kubectl logs -n "$NS" -l "workflows.argoproj.io/workflow=$WF" -c main --prefix --tail=-1 --max-log-requests=20
  fi
fi
