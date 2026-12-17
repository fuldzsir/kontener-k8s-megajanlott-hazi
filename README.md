# Kétszintű felhőnatív webalkalmazás Kubernetes HPA és Helm segítségével

**Név:** Gyurátz Máté  
**Neptun-kód:** `JXZDGY`  
**Kubernetes Namespace:** `jxzdgy`  
**Dátum:** 2026.12.17.  
**Választott portok:**  
- Python `ClusterIP` Service port (`RandomPort-1`): `8000`
- Nginx `NodePort` Service port (`RandomPort-2`): `32100`

---

## 1. Alkalmazás áttekintése

A feladatban egy kétszintű webalkalmazást raktam össze Kubernetesben, majd becsomagoltam Helmbe. Minden komponens a saját Neptun-kódomról elnevezett `jxzdgy` namespace-ben fut:

- **Nginx frontend (`nginx-frontend`):** a hivatalos `nginx:alpine` image-et használja, ConfigMapból kapja az `index.html`-t és az `nginx.conf`-ot, majd reverse proxyként továbbküldi az `/api/...` és `/health` kéréseket a backend Service-nek. Kívülről a `32100`-as `NodePort`-on érhető el.
- **Python backend (`python-backend`):** egy Flask-es webalkalmazás (`python-app/app.py`, `APP_MODE=server`), ami az `/api/message`, `/api/info`, `/api/compute` és `/health` endpointokat adja ki az `5000`-es porton. 2 replikával indul, belső `ClusterIP` Service-en (`8000`-es porton) érhető el, és HPA skálázza `2` és `5` replika között.
- **Load generator (`python-load-generator`):** pontosan ugyanazt a Docker image-et használja, mint a backend, csak `APP_MODE=load-generator` módban. ConfigMapból kapja a paramétereket, és `ThreadPoolExecutor` segítségével küldözgeti a párhuzamos `/api/compute` kéréseket a backend Service-re.

---

## 2. Architektúra

```mermaid
flowchart LR
    Client["Böngésző / HTTP Kliens"] -->|NodePort: 32100| NginxSvc["Service: nginx-frontend\n(NodePort, 32100 -> 80)"]
    NginxSvc --> NginxPod["Deployment: nginx-frontend\n(1 replica)"]
    NginxCM["ConfigMap: nginx-config\n(nginx.conf, index.html)"] -.->|mount| NginxPod

    NginxPod -->|DNS: http://python-backend:8000| PySvc["Service: python-backend\n(ClusterIP, 8000 -> 5000)"]
    LoadPod["Deployment: python-load-generator\n(1 replica, APP_MODE=load-generator)"] -->|DNS: http://python-backend:8000/api/compute| PySvc
    LoadCM["ConfigMap: load-generator-config"] -.->|envFrom| LoadPod

    PySvc --> PyPods["Deployment: python-backend\n(2–5 replicas, APP_MODE=server)"]
    HPA["HPA: python-hpa\n(CPU target: 50%, min: 2, max: 5)"] -.->|scales| PyPods
```

---

## 3. Docker image készítése

A Python backend és a load generator is ugyanazt a `python-app/Dockerfile`-ból buildelt image-et használja, csak az `APP_MODE` környezeti változó mondja meg, melyik módban induljon el.

### 3.1. Build és feltöltés Docker Hub-ra

Mivel Mac-en (`arm64`) dolgozom, a klaszter viszont `amd64`-es, `--platform linux/amd64` flaggel buildeltem le az image-et, és feltöltöttem a `gyuratzmate/python-homework:1.0` repómba Docker Hub-ra:

```text
gyuratzmate@Mac-2 ~ % cd kubernetes-homework/python-app

gyuratzmate@Mac-2 python-app % docker build --platform linux/amd64 -t gyuratzmate/python-homework:1.0 .
[+] Building 18.5s (11/11) FINISHED                               docker:orbstack
 => [internal] load build definition from Dockerfile                         0.0s
 => => transferring dockerfile: 229B                                         0.0s
 => [internal] load metadata for docker.io/library/python:3.11-slim          1.7s
 => [internal] load .dockerignore                                            0.0s
 => [1/5] FROM docker.io/library/python:3.11-slim@sha256:7032841967d07aa3353905945dc1  2.0s
 => [2/5] WORKDIR /app                                                       0.4s
 => [3/5] COPY requirements.txt .                                            0.0s
 => [4/5] RUN pip install --no-cache-dir -r requirements.txt                13.7s
 => [5/5] COPY app.py .                                                      0.1s
 => exporting to image                                                       0.5s
 => => naming to docker.io/gyuratzmate/python-homework:1.0                   0.0s

gyuratzmate@Mac-2 python-app % docker push gyuratzmate/python-homework:1.0
The push refers to repository [docker.io/gyuratzmate/python-homework]
40748add9f4f: Pushed
44136fa355b3: Mounted from moby/buildkit
ac4f3e55c849: Pushed
89f5c63b7967: Pushed
03bf319e97a9: Pushed
7cb68d39cd28: Pushed
74c96c42807e: Pushed
c6bae582d63b: Pushed
f39388396944: Pushed
440c2286120a: Pushed
1.0: digest: sha256:3fe2fdada605c0f05bc0f3f4202201d4cd0ef55a6faf971712961a9070135c9d size: 856
```

---

## 4. Kubernetes telepítés

### 4.1. Kezdeti telepítés az egyetemi klaszteren és áttérés saját klaszterre

A feladatot először a közös egyetemi Kubernetes klaszteren (`kube@130.127.132.222`) kezdtem el: létrehoztam a munkakönyvtárat és a `jxzdgy` namespace-t, majd ellenőriztem, hogy a `32100`-as `NodePort` szabad-e:

```text
gyuratzmate@Mac-2 Megajalnott jegy % ssh -i ./kulcs.pem kube@130.127.132.222

kube@jump:~$ cd work/

kube@jump:~/work$ mkdir -p JXZDGY/kubernetes-homework/

kube@jump:~/work$ cd JXZDGY/kubernetes-homework/

kube@jump:~/work/JXZDGY/kubernetes-homework$ kubectl create ns jxzdgy
namespace/jxzdgy created

kube@jump:~/work/JXZDGY/kubernetes-homework$ kubectl get svc -A | grep 32100

kube@jump:~/work/JXZDGY/kubernetes-homework$ mkdir k8s

kube@jump:~/work/JXZDGY/kubernetes-homework$ ls
k8s
```

Feltöltöttem és alkalmaztam az alap manifesteket (`python-deployment.yaml`, `python-service.yaml`, `nginx-configmap.yaml`, `nginx-deployment.yaml`, `nginx-service.yaml`):

```text
kube@jump:~/work/JXZDGY/kubernetes-homework$ cd k8s

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl apply -f python-deployment.yaml
deployment.apps/python-backend created

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl apply -f python-service.yaml
service/python-backend created

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl apply -f nginx-configmap.yaml
configmap/nginx-config created

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl apply -f nginx-deployment.yaml
deployment.apps/nginx-frontend created

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl apply -f nginx-service.yaml
service/nginx-frontend created

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl get all -n jxzdgy
NAME                                  READY   STATUS    RESTARTS   AGE
pod/nginx-frontend-9ff5fbb8f-tzn5j    0/1     Pending   0          41s
pod/python-backend-8494bf4975-std92   0/1     Pending   0          69s
pod/python-backend-8494bf4975-zjz67   0/1     Pending   0          69s

NAME                     TYPE        CLUSTER-IP       EXTERNAL-IP   PORT(S)        AGE
service/nginx-frontend   NodePort    10.103.198.43    <none>        80:32100/TCP   37s
service/python-backend   ClusterIP   10.101.190.202   <none>        8000/TCP       58s

NAME                             READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/nginx-frontend   0/1     1            0           41s
deployment.apps/python-backend   0/2     2            0           69s

NAME                                        DESIRED   CURRENT   READY   AGE
replicaset.apps/nginx-frontend-9ff5fbb8f    1         1         0       41s
replicaset.apps/python-backend-8494bf4975   2         2         0       69s

kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl get pods -n jxzdgy -o wide
NAME                              READY   STATUS    RESTARTS   AGE   IP       NODE     NOMINATED NODE   READINESS GATES
nginx-frontend-9ff5fbb8f-tzn5j    0/1     Pending   0          52s   <none>   <none>   <none>           <none>
python-backend-8494bf4975-std92   0/1     Pending   0          80s   <none>   <none>   <none>           <none>
python-backend-8494bf4975-zjz67   0/1     Pending   0          80s   <none>   <none>   <none>           <none>
```

Az erőforrások létrejöttek, azonban a Podok `Pending` állapotban maradtak. A `kubectl get events -n jxzdgy` és `kubectl describe nodes` ellenőrzése alapján a közös klaszter mind a négy worker node-ja 99%-os CPU `request` foglaltságon volt más hallgatók futó terhelései miatt:

```text
Warning   FailedScheduling    pod/nginx-frontend-9ff5fbb8f-tzn5j     0/5 nodes are available: 1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: }, 4 Insufficient cpu.
Warning   FailedScheduling    pod/python-backend-8494bf4975-std92    0/5 nodes are available: 1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: }, 4 Insufficient cpu.
```

```text
kube@jump:~/work/JXZDGY/kubernetes-homework/k8s$ kubectl describe nodes | grep -E "^Name:|cpu "
Name:               master
  cpu                1150m (28%)  950m (23%)
Name:               node-1
  cpu                7961m (99%)   28700m (358%)
Name:               node-2
  cpu                3970m (99%)   17600m (440%)
Name:               node-3
  cpu                7991m (99%)   28100m (351%)
Name:               node-4
  cpu                3964m (99%)   12600m (315%)
```

Mivel a közös klaszteren nem volt szabad CPU kapacitás a Podok (és különösen a későbbi 2–5 replikás HPA skálázás) elindításához, a `kubectl delete ns jxzdgy` paranccsal letakarítottam a közös klaszterről a `Pending` erőforrásokat, majd a feladatkiírás 10.3-as pontja (*„Alternatively, you may use your own K8s cluster”*) alapján áttértem egy saját Proxmox VM-ben futó Kubernetes klaszterre (`k8s-lab`, `192.168.100.20`, Ubuntu 24.04 + `k3s v1.37.4+k3s1`, 4 vCPU, 4 GB RAM).

### 4.2. Telepítés a saját Kubernetes klaszteren (`k8s-lab`)

A saját klaszteren (`ssh k8s-lab`) előkészítettem a munkakönyvtárat, létrehoztam a `jxzdgy` namespace-t, és ellenőriztem a node állapotát valamint a Metrics Server erőforrás-adatait (`kubectl get nodes`, `kubectl top nodes`):

```text
gyuratzmate@Mac-2 Megajalnott jegy % ssh k8s-lab

ubuntu@k8s-lab:~$ mkdir -p ~/kubernetes-homework/k8s

ubuntu@k8s-lab:~$ cd kubernetes-homework

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl create ns jxzdgy
namespace/jxzdgy created

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl get nodes
NAME      STATUS   ROLES           AGE   VERSION
k8s-lab   Ready    control-plane   10m   v1.37.4+k3s1

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl top nodes
NAME      CPU(cores)   CPU(%)   MEMORY(bytes)   MEMORY(%)
k8s-lab   81m          2%       879Mi           22%
```

Ezután feltöltöttem a YAML fájlokat, és egyesével elindítottam az alkalmazás alapkomponenseit:

```text
ubuntu@k8s-lab:~/kubernetes-homework$ cd k8s/

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f python-deployment.yaml
deployment.apps/python-backend created

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f python-service.yaml
service/python-backend created

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f nginx-configmap.yaml
configmap/nginx-config created

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f nginx-deployment.yaml
deployment.apps/nginx-frontend created

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f nginx-service.yaml
service/nginx-frontend created

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get all -n jxzdgy
NAME                                  READY   STATUS    RESTARTS   AGE
pod/nginx-frontend-7859d79798-wjkk8   1/1     Running   0          15s
pod/python-backend-6fb6b7bcbf-6hgvz   1/1     Running   0          31s
pod/python-backend-6fb6b7bcbf-rtrnk   1/1     Running   0          31s

NAME                     TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)        AGE
service/nginx-frontend   NodePort    10.43.239.156   <none>        80:32100/TCP   10s
service/python-backend   ClusterIP   10.43.59.74     <none>        8000/TCP       26s

NAME                             READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/nginx-frontend   1/1     1            1           15s
deployment.apps/python-backend   2/2     2            2           31s

NAME                                        DESIRED   CURRENT   READY   AGE
replicaset.apps/nginx-frontend-7859d79798   1         1         1       15s
replicaset.apps/python-backend-6fb6b7bcbf   2         2         2       31s

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get pods -n jxzdgy -o wide
NAME                              READY   STATUS    RESTARTS   AGE   IP           NODE      NOMINATED NODE   READINESS GATES
nginx-frontend-7859d79798-wjkk8   1/1     Running   0          26s   10.42.0.12   k8s-lab   <none>           <none>
python-backend-6fb6b7bcbf-6hgvz   1/1     Running   0          42s   10.42.0.10   k8s-lab   <none>           <none>
python-backend-6fb6b7bcbf-rtrnk   1/1     Running   0          42s   10.42.0.11   k8s-lab   <none>           <none>
```

Mindhárom Pod (`nginx-frontend` és 2 db `python-backend`) `1/1 Running` állapotba került a `k8s-lab` node-on (`10.42.0.10`, `10.42.0.11`, `10.42.0.12`).

### 4.3. Működés ellenőrzése (Frontend, `/api/message`, `/api/info`, `/api/compute`)

A `http://192.168.100.20:32100` `NodePort` végponton `curl`-lel ellenőriztem a HTML frontendet, a `/api/message` választ, a két `python-backend` Pod közötti terheléselosztást (`/api/info` 6 egymás utáni hívással), valamint a CPU-intenzív `/api/compute?seconds=3` végpontot:

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ curl -s http://192.168.100.20:32100/ | head -n 20
<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="UTF-8" />
  <title>Kubernetes Homework - Two-Tier Web App</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 760px; margin: 40px auto; padding: 0 16px; color: #1f2937; }
    h1 { font-size: 1.6rem; }
    button { padding: 10px 16px; margin-right: 8px; margin-bottom: 8px; cursor: pointer; border: 1px solid #cbd5e1; border-radius: 6px; background: #f8fafc; font-weight: 500; }
    button:hover { background: #e2e8f0; }
    pre { background: #0f172a; color: #e2e8f0; padding: 16px; border-radius: 8px; overflow-x: auto; min-height: 80px; }
  </style>
</head>
<body>
  <h1>Kubernetes Homework – Two-Tier Web Application (JXZDGY)</h1>
  <p>Nginx Reverse Proxy + Python Flask Backend</p>

  <div>
    <button onclick="callApi('/api/message')">Get Message (/api/message)</button>
    <button onclick="callApi('/api/info')">Get Backend Info (/api/info)</button>

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ curl -s http://192.168.100.20:32100/api/message
{"application":"Kubernetes homework","message":"Hello from Python!"}

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ for i in {1..6}; do curl -s http://192.168.100.20:32100/api/info; echo; done
{"hostname":"python-backend-6fb6b7bcbf-rtrnk","version":"1.0"}
{"hostname":"python-backend-6fb6b7bcbf-6hgvz","version":"1.0"}
{"hostname":"python-backend-6fb6b7bcbf-6hgvz","version":"1.0"}
{"hostname":"python-backend-6fb6b7bcbf-6hgvz","version":"1.0"}
{"hostname":"python-backend-6fb6b7bcbf-rtrnk","version":"1.0"}
{"hostname":"python-backend-6fb6b7bcbf-6hgvz","version":"1.0"}

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ curl -s "http://192.168.100.20:32100/api/compute?seconds=3"
{"calculation":"prime numbers","execution_time":3.0,"hostname":"python-backend-6fb6b7bcbf-6hgvz","result":104602}
```

A böngészőben a `http://192.168.100.20:32100` címen az Nginx által kiszolgált felület és a `/api/message` proxyzott válasza is helyesen megjelent:

![Működő Nginx frontend és /api/message válasz böngészőben](screenshots/nginx-frontend-browser.png)

---

## 5. Terhelésgenerálás

A `python-load-generator` Deployment a `load-generator-config` ConfigMapból kapja a terhelési paramétereket `envFrom` segítségével:
- `BACKEND_URL`: A Python backend `ClusterIP` Service DNS-címe (`http://python-backend:8000`)
- `REQUEST_INTERVAL`: Várakozási idő két köteg között (mp)
- `COMPUTE_DURATION`: Egy `/api/compute` kérés számítási ideje (mp)
- `CONCURRENT_REQUESTS`: Egy kötegen belüli párhuzamos kérések száma

A ConfigMap módosítása után a környezeti változók frissítéséhez újra kell indítani a Deploymentet (`kubectl rollout restart deployment/python-load-generator -n jxzdgy`).

### 5.1. Terhelési kísérletek (Low / Medium / High load)

| Kísérlet | `REQUEST_INTERVAL` | `COMPUTE_DURATION` | `CONCURRENT_REQUESTS` | Megfigyelt CPU (`python-backend`) | Eredmény / megjegyzés |
|---|---|---|---|---|---|
| Low load | `5` | `1` | `1` | `31m` + `45m` (`76m` összesen) | Alacsony terhelés (beállt állapot) |
| Medium load | `2` | `5` | `3` | `315m` + `375m` (`690m` összesen) | Jelentősen megnövekedett CPU-terhelés |
| High load | `1` | `10` | `10` | `435m` + `472m` (`907m` összesen) | Közel az `500m` CPU limithez (intenzív terhelés) |

```text
# High load (REQUEST_INTERVAL=1, COMPUTE_DURATION=10, CONCURRENT_REQUESTS=10)
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl top pods -n jxzdgy
NAME                                     CPU(cores)   MEMORY(bytes)
nginx-frontend-7859d79798-wjkk8          0m           4Mi
python-backend-6fb6b7bcbf-6hgvz          435m         26Mi
python-backend-6fb6b7bcbf-rtrnk          472m         26Mi
python-load-generator-86c79dd9fd-2frfx   2m           27Mi
```

---

## 6. Erőforrás-kezelés

Mindhárom Deployment tartalmaz CPU és memória `requests` és `limits` beállításokat:

| Komponens | CPU Request | CPU Limit | Memory Request | Memory Limit |
|---|---|---|---|---|
| Python backend (`python-backend`) | `100m` | `500m` | `128Mi` | `256Mi` |
| Nginx frontend (`nginx-frontend`) | `50m` | `250m` | `64Mi` | `128Mi` |
| Load generator (`python-load-generator`) | `50m` | `200m` | `64Mi` | `128Mi` |

### 6.1. Erőforrás-használat megfigyelése

A `kubectl top pods -n jxzdgy` méréseiből jól látszott, hogy nagy terhelés alatt a `python-backend` Podok (`435m` és `472m`) majdnem elérték az `500m`-es CPU limitet, miközben az `nginx-frontend` (`0m`, `4Mi`) és a `python-load-generator` (`2m`, `27Mi`) szinte alig használt CPU-t.

### 6.2. Kérdések az erőforrás-kezeléshez

A CPU `request` azt adja meg, hogy minimum mennyi CPU-t kell biztosítania a Kubernetesnek ahhoz, hogy egyáltalán el tudja indítani a Podot egy node-on, míg a `limit` a felső korlát, aminél többet akkor sem tud fogyasztani a konténer, ha amúgy lenne még szabad kapacitás.

Ha egy konténer több CPU-t akar használni a limitjénél, akkor a Kubernetes nem lövi ki a Podot, hanem visszafogja a CPU-idejét (CPU throttling). Ilyenkor az alkalmazás fut tovább, legfeljebb lassabb lesz. Memóriánál viszont más a helyzet: ott ha átlépi a `limit`-et, a kernel leállítja a folyamatot `OOMKilled` hibával, és a Pod újraindul.

A CPU `request` a HPA miatt is kulcsfontosságú, mert a HPA a célértéket (nálam 50%-ot) mindig a `request`-hez képest számolja, nem a `limit`-hez. Ha nincs beállítva CPU `request`, a HPA nem tud százalékot számolni és nem fog skálázni.

A high-load tesztnél egyértelműen a `python-backend` fogyasztja a legtöbb CPU-t, mert ott fut a prímszám-számítás a `/api/compute` kéréseknél, míg az Nginx és a load-generator csak továbbítja illetve küldözgeti a HTTP kéréseket.

---

## 7. Horizontal Pod Autoscaling (HPA)

A `python-hpa.yaml` (`autoscaling/v2`) a `python-backend` Deploymentet skálázza `2` és `5` replika között, `50%`-os átlagos CPU-kihasználtsági célértékkel (`averageUtilization: 50`).

### 7.1. Experiment A – Minimum replikaszám

Alacsony terhelés mellett (`REQUEST_INTERVAL=15`, `COMPUTE_DURATION=1`, `CONCURRENT_REQUESTS=1`) a CPU-kihasználtság `50%` alatt (`2%–29%`) marad, így a `python-backend` replikaszáma stabilan `2`:

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get hpa -n jxzdgy -w
NAME         REFERENCE                   TARGETS        MINPODS   MAXPODS   REPLICAS   AGE
python-hpa   Deployment/python-backend   cpu: 27%/50%   2         5         2          4s
python-hpa   Deployment/python-backend   cpu: 18%/50%   2         5         2          15s
python-hpa   Deployment/python-backend   cpu: 29%/50%   2         5         2          30s
python-hpa   Deployment/python-backend   cpu: 2%/50%    2         5         2          45s
```

### 7.2. Experiment B – Skálázás felfelé (Scale up)

Magas terhelés hatására a backend Podok CPU-használata meghaladja a `50%`-ot (`~50m` felett a `100m` requesthez képest), így a HPA növeli a replikák számát, legfeljebb `5`-ig.

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f load-profiles/load-high.yaml
configmap/load-generator-config configured

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl rollout restart deployment/python-load-generator -n jxzdgy
deployment.apps/python-load-generator restarted

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get hpa -n jxzdgy -w
NAME         REFERENCE                   TARGETS        MINPODS   MAXPODS   REPLICAS   AGE
python-hpa   Deployment/python-backend   cpu: 19%/50%   2         5         2          94s
python-hpa   Deployment/python-backend   cpu: 43%/50%   2         5         2          105s
python-hpa   Deployment/python-backend   cpu: 246%/50%  2         5         2          2m
python-hpa   Deployment/python-backend   cpu: 326%/50%  2         5         4          2m15s
python-hpa   Deployment/python-backend   cpu: 463%/50%  2         5         5          2m30s
```

Az 5 replika elérése után mind az 5 `python-backend` Pod aktívan dolgozott (átlag `338m`, összesen `1690m` CPU):

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl top pods -n jxzdgy
NAME                                     CPU(cores)   MEMORY(bytes)
nginx-frontend-7859d79798-wjkk8          0m           4Mi
python-backend-6fb6b7bcbf-6hgvz          402m         26Mi
python-backend-6fb6b7bcbf-ddl95          214m         26Mi
python-backend-6fb6b7bcbf-qvmht          443m         26Mi
python-backend-6fb6b7bcbf-rl4w4          186m         26Mi
python-backend-6fb6b7bcbf-rtrnk          445m         26Mi
python-load-generator-5c7dc78d98-6gqn8   1m           27Mi

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl describe hpa python-hpa -n jxzdgy
Metrics:                                               ( current / target )
  resource cpu on pods  (as a percentage of request):  338% (338m) / 50%
Deployment pods:                                       5 current / 5 desired
Conditions:
  ScalingLimited  True    TooManyReplicas      the desired replica count is more than the maximum replica count
Events:
  Normal  SuccessfulRescale  76s   horizontal-pod-autoscaler  New size: 4; reason: cpu resource utilization (percentage of request) above target
  Normal  SuccessfulRescale  61s   horizontal-pod-autoscaler  New size: 5; reason: cpu resource utilization (percentage of request) above target
```

### 7.3. Experiment C – Skálázás lefelé (Scale down)

A terhelés csökkentése (`load-low.yaml` aktiválása `REQUEST_INTERVAL=15` értékkel) után a CPU-kihasználtság `1%–17%` közé esett, majd az 5 perces stabilizációs időszak leteltével (`11m`-nél) a HPA automatikusan visszaállította a replikaszámot `5`-ről `2`-re:

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl apply -f load-profiles/load-low.yaml
configmap/load-generator-config configured

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl rollout restart deployment/python-load-generator -n jxzdgy
deployment.apps/python-load-generator restarted

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get hpa -n jxzdgy -w
NAME         REFERENCE                   TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
python-hpa   Deployment/python-backend   cpu: 455%/50%   2         5         5          4m46s
...
python-hpa   Deployment/python-backend   cpu: 192%/50%   2         5         5          5m45s
python-hpa   Deployment/python-backend   cpu: 7%/50%     2         5         5          6m
python-hpa   Deployment/python-backend   cpu: 1%/50%     2         5         5          7m1s
python-hpa   Deployment/python-backend   cpu: 9%/50%     2         5         5          10m
python-hpa   Deployment/python-backend   cpu: 1%/50%     2         5         5          10m
python-hpa   Deployment/python-backend   cpu: 10%/50%    2         5         2          11m
python-hpa   Deployment/python-backend   cpu: 21%/50%    2         5         2          11m
python-hpa   Deployment/python-backend   cpu: 14%/50%    2         5         2          12m
```

### 7.4. Hogyan függ össze a CPU request, a kihasználtság és a HPA?

A `python-backend` Podok CPU `request`-je `100m`. A HPA a `metrics-server` adataiból megnézi a jelenlegi CPU-használatot, és elosztja ezzel a `100m`-mel – vagyis például `75m` fogyasztás `75%`-nak számít. Mivel nálam `50%` a célérték, efölött új Podokat indít egészen `5`-ig, hogy eloszoljon a terhelés; ha pedig tartósan `50%` alá esik a kihasználtság, kb. 5 perc várakozás után visszaveszi a replikák számát `2`-re.

---

## 8. Hibatűrés és konfigurációfrissítés

### 8.1. Python backend Pod törlése

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl delete pod python-backend-6fb6b7bcbf-6hgvz -n jxzdgy
pod "python-backend-6fb6b7bcbf-6hgvz" deleted from jxzdgy namespace

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get pods -n jxzdgy
NAME                                    READY   STATUS        RESTARTS   AGE
nginx-frontend-7859d79798-wjkk8         1/1     Running       0          74m
python-backend-6fb6b7bcbf-6hgvz         1/1     Terminating   0          75m
python-backend-6fb6b7bcbf-rtrnk         1/1     Running       0          75m
python-backend-6fb6b7bcbf-sbwjj         1/1     Running       0          15s
python-load-generator-65d758498-ck9v5   1/1     Running       0          11m

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get pods -n jxzdgy
NAME                                    READY   STATUS    RESTARTS   AGE
nginx-frontend-7859d79798-wjkk8         1/1     Running   0          75m
python-backend-6fb6b7bcbf-rtrnk         1/1     Running   0          75m
python-backend-6fb6b7bcbf-sbwjj         1/1     Running   0          34s
python-load-generator-65d758498-ck9v5   1/1     Running   0          12m
```

### 8.2. Nginx frontend Pod törlése

```text
ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl delete pod nginx-frontend-7859d79798-wjkk8 -n jxzdgy
pod "nginx-frontend-7859d79798-wjkk8" deleted from jxzdgy namespace

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ kubectl get pods -n jxzdgy
NAME                                    READY   STATUS    RESTARTS   AGE
nginx-frontend-7859d79798-hqqps         1/1     Running   0          10s
python-backend-6fb6b7bcbf-rtrnk         1/1     Running   0          76m
python-backend-6fb6b7bcbf-sbwjj         1/1     Running   0          82s
python-load-generator-65d758498-ck9v5   1/1     Running   0          12m

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ curl -s http://192.168.100.20:32100/api/message
{"application":"Kubernetes homework","message":"Hello from Python!"}

ubuntu@k8s-lab:~/kubernetes-homework/k8s$ curl -s http://192.168.100.20:32100/ | head -n 5
<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="UTF-8" />
  <title>Kubernetes Homework - Two-Tier Web App</title>
```

### 8.3. Hogyan működik a hibatűrés a Kubernetesben?

A `Deployment` írja le, hogy milyen image-ből, milyen beállításokkal és hány példányban fusson az alkalmazás, és ő kezeli a rolling update-eket is. Alatta a `ReplicaSet` felel azért, hogy tényleg mindig meglegyen a kért darabszámú futó Pod: ha egyet törlök, egyből indít helyette egy másikat.

A `Service` azért kell, mert egy újonnan létrejött Pod mindig más belső IP-címet kap, a Service viszont ad egy állandó DNS-nevet (`python-backend:8000`) és elosztja a forgalmat a működő Podok között. Emiatt egy `python-backend` Pod törlésekor sem áll le a kiszolgálás: a 2 replika közül a másik tovább válaszol, amíg a ReplicaSet pótolja a kiesett példányt (az Nginxnél, mivel csak 1 replikás, addig tart a kiesés, amíg az új Pod el nem indul).

Ha törlök egy Python Podot, attól a HPA replikaszáma nem csökken le: a ReplicaSet azonnal visszapótolja a hiányzó példányt a kívánt számra. Legfeljebb annyi történik átmenetileg, hogy amíg az új Pod nem áll fel, a maradék Podokra picit nagyobb CPU-terhelés jut.

### 8.4. Konfiguráció- és alkalmazásfrissítések (Nginx ConfigMap, Python `2.0`, Load Generator ConfigMap)

**Nginx ConfigMap frissítése:**
```text
ubuntu@k8s-lab:~/kubernetes-homework$ kubectl create configmap nginx-config --from-file=nginx.conf=nginx/nginx.conf --from-file=index.html=nginx/index.html -n jxzdgy --dry-run=client -o yaml | kubectl apply -f -
configmap/nginx-config configured

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl rollout restart deployment/nginx-frontend -n jxzdgy
deployment.apps/nginx-frontend restarted

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl rollout status deployment/nginx-frontend -n jxzdgy
Waiting for deployment "nginx-frontend" rollout to finish: 1 old replicas are pending termination...
deployment "nginx-frontend" successfully rolled out

ubuntu@k8s-lab:~/kubernetes-homework$ curl -s http://192.168.100.20:32100/ | grep "<h1"
  <h1>Kubernetes Homework – Two-Tier Web Application (JXZDGY)(ConfigMap Updated)</h1>
```

**Python alkalmazás frissítése (`1.0 -> 2.0`) rolling update:**
```text
ubuntu@k8s-lab:~/kubernetes-homework$ kubectl set image deployment/python-backend python-backend=gyuratzmate/python-homework:2.0 -n jxzdgy
deployment.apps/python-backend image updated

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl set env deployment/python-backend APP_VERSION=2.0 -n jxzdgy
deployment.apps/python-backend env updated

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl rollout status deployment/python-backend -n jxzdgy
Waiting for deployment "python-backend" rollout to finish: 1 out of 2 new replicas have been updated...
Waiting for deployment "python-backend" rollout to finish: 1 old replicas are pending termination...
deployment "python-backend" successfully rolled out

ubuntu@k8s-lab:~/kubernetes-homework$ curl -s http://192.168.100.20:32100/api/message
{"application":"Kubernetes homework","message":"Hello from Python v2.0!"}

ubuntu@k8s-lab:~/kubernetes-homework$ curl -s http://192.168.100.20:32100/api/info
{"hostname":"python-backend-6fcf469d9c-vnbc4","version":"2.0"}
```

*(A Load Generator ConfigMap frissítését és a Deployment `rollout restart`-tal való újraindítását a 5.1-es és 7.1–7.3-as fejezetek terhelési profil-váltásai közben igazoltam `load-high.yaml` és `load-low.yaml` között.)*

---

## 9. Helm csomagolás és automatizált telepítés

A teljes alkalmazás Kubernetes erőforrásai a `helm/webapp/` Helm chartba lettek csomagolva (`Chart.yaml`, `values.yaml`, `templates/`), a telepítést és frissítést pedig a gyökérben található `./deploy.sh` szkript végzi a `jxzdgy` namespace-be (`--create-namespace` opcióval).

### 9.1. Használt parancsok

```bash
# Chart ellenőrzése és renderelése
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace jxzdgy

# Telepítés / frissítés egyetlen paranccsal
./deploy.sh

# Release megtekintése
helm list -n jxzdgy
helm status webapp -n jxzdgy
helm get values webapp -n jxzdgy

# Eltávolítás
helm uninstall webapp -n jxzdgy
```

**Validálás (`helm lint`), sablonozás (`helm template`) és telepítés (`./deploy.sh`):**
```text
ubuntu@k8s-lab:~/kubernetes-homework$ helm lint ./helm/webapp
==> Linting ./helm/webapp
[INFO] Chart.yaml: icon is recommended

1 chart(s) linted, 0 chart(s) failed

ubuntu@k8s-lab:~/kubernetes-homework$ ./deploy.sh
Telepítés / frissítés indítása (release: webapp, namespace: jxzdgy)...
Release "webapp" does not exist. Installing it now.
NAME: webapp
LAST DEPLOYED: Thu Dec 17 16:31:28 2026
NAMESPACE: jxzdgy
STATUS: deployed
REVISION: 1

ubuntu@k8s-lab:~/kubernetes-homework$ helm list -n jxzdgy
NAME  	NAMESPACE	REVISION	UPDATED                                	STATUS  	CHART         	APP VERSION
webapp	jxzdgy   	1       	2026-12-17 16:31:28.508154043 +0000 UTC	deployed	jxzdgyhw-0.1.0	1.0
```

**Konfiguráció módosítása (`values.yaml`: `requestInterval: 1 -> 2`) és `./deploy.sh` upgrade:**
```text
ubuntu@k8s-lab:~/kubernetes-homework$ ./deploy.sh
Telepítés / frissítés indítása (release: webapp, namespace: jxzdgy)...
Release "webapp" has been upgraded. Happy Helming!
NAME: webapp
LAST DEPLOYED: Thu Dec 17 16:35:16 2026
NAMESPACE: jxzdgy
STATUS: deployed
REVISION: 3

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl describe configmap load-generator-config -n jxzdgy
Name:         load-generator-config
Namespace:    jxzdgy
Data
====
BACKEND_URL:
----
http://python-backend:8000

COMPUTE_DURATION:
----
5

CONCURRENT_REQUESTS:
----
3

REQUEST_INTERVAL:
----
2
```

**Eltávolítás (`helm uninstall`) és újratelepítés (`./deploy.sh`):**
```text
ubuntu@k8s-lab:~/kubernetes-homework$ helm uninstall webapp -n jxzdgy
release "webapp" uninstalled

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl get all -n jxzdgy
NAME                                         READY   STATUS        RESTARTS   AGE
pod/nginx-frontend-78856b84b4-qqp9d          1/1     Terminating   0          4m33s
pod/python-backend-6fb6b7bcbf-cbpzd          1/1     Terminating   0          4m33s
pod/python-backend-6fb6b7bcbf-g6hkq          1/1     Terminating   0          33s
pod/python-backend-6fb6b7bcbf-kckc8          1/1     Terminating   0          33s
pod/python-backend-6fb6b7bcbf-l8fxg          1/1     Terminating   0          3m33s
pod/python-backend-6fb6b7bcbf-l8xhw          1/1     Terminating   0          18s
pod/python-load-generator-5f485bb884-xhfhm   1/1     Terminating   0          44s

ubuntu@k8s-lab:~/kubernetes-homework$ kubectl get ns jxzdgy
NAME     STATUS   AGE
jxzdgy   Active   98m

ubuntu@k8s-lab:~/kubernetes-homework$ ./deploy.sh
Telepítés / frissítés indítása (release: webapp, namespace: jxzdgy)...
Release "webapp" does not exist. Installing it now.
NAME: webapp
LAST DEPLOYED: Thu Dec 17 16:36:01 2026
NAMESPACE: jxzdgy
STATUS: deployed
REVISION: 1
```

### 9.2. Mi történik `helm uninstall` esetén?

A `helm uninstall webapp -n jxzdgy` eltávolítja az összes erőforrást, amit a Helm release létrehozott (Deploymenteket, Service-eket, ConfigMapeket és a HPA-t). Maga a `jxzdgy` namespace viszont megmarad (`Active`), mivel a `--create-namespace` kapcsolóval jött létre és nincs benne a chart sablonjaiban, így a `./deploy.sh` újbóli futtatásával minden egyből újratelepíthető.

---

## 10. Teszteredmények összefoglalása

A fenti lépések során végigpróbáltam a teljes rendszert a `jxzdgy` namespace-ben:

- az Nginx frontend (`http://192.168.100.20:32100`) kiszolgálja a HTML felületet és továbbítja az `/api/message`, `/api/info` és `/api/compute` kéréseket a 2 replikás Python backend felé (eltérő backend hostname-ekkel);
- a `kubectl top pods` mérések igazolták, hogy Low (`31m + 45m`), Medium (`315m + 375m`) és High (`435m + 472m`) terhelésnél szépen nő a backend Podok CPU-használata;
- a HPA Low loadnál 2 replikán tartotta a backendet, High loadnál felvitte 5-ig (`cpu: 463%/50%`), majd terheléscsökkentés után visszavette 2-re;
- kézi Pod törlés után a Python és az Nginx Pod is automatikusan újraindult, és az Nginx ConfigMap valamint a `python-homework:2.0` rolling update is működött;
- végül a Helm chart (`helm lint`, `./deploy.sh`, `values.yaml` upgrade `REVISION: 3`-ra, `helm uninstall` és újratelepítés) is hiba nélkül lefutott.
