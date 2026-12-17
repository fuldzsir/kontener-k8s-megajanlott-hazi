# jxzdgyhw Helm Chart

Ez a Helm chart a kétszintű (Nginx + Python Flask) webalkalmazást, a terhelésgenerátort és a Horizontal Pod Autoscaler (HPA) erőforrásokat telepíti a `jxzdgy` namespace-be.

## Használat

```bash
# Validálás
helm lint ./helm/webapp

# Sablonok előnézete
helm template webapp ./helm/webapp --namespace jxzdgy

# Telepítés / frissítés
./deploy.sh

# Eltávolítás
helm uninstall webapp -n jxzdgy
```

## Főbb konfigurálható paraméterek (`values.yaml`)

- `python.image.repository`, `python.image.tag`: Python backend és load-generator közös image.
- `python.replicas`, `python.resources`: Kezdeti replikaszám és erőforrás-korlátok.
- `python.service.port`: A belső `ClusterIP` Service portja (`8000`).
- `hpa.minReplicas`, `hpa.maxReplicas`, `hpa.targetCPUUtilizationPercentage`: HPA határok és CPU cél.
- `nginx.replicas`, `nginx.service.nodePort`, `nginx.resources`: Frontend beállítások és külső `NodePort` (`32100`).
- `loadGenerator.replicas`, `loadGenerator.resources`, `loadGenerator.config.*`: Terhelésgenerátor paraméterei.
