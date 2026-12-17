# Kubernetes NHF - WLSE5U

## 1. Alkalmazás áttekintése

Kétszintű webalkalmazás és különálló terhelésgenerátor a wlse5u namespace-ben (a Kubernetes névtérnevek és a helm lint miatt kisbetűs a wlse5u namespace és a wlse5uhw chart név is):

- nginx-frontend: hivatalos nginx:1.27-alpine image, 1 replika, ConfigMapből csatolt HTML és reverse proxy konfig, NodePort 30080.
- python-backend: saját python-homework:1.0 image (APP_MODE=server), 2-5 replika (HPA), ClusterIP 8000, négy végpont (/api/message, /api/info, /api/compute, /health).
- python-load-generator: ugyanaz a python-homework:1.0 image (APP_MODE=load-generator), 1 replika, ConfigMapből vezérelt terhelés közvetlenül a backend Service-re.

Repó felépítése: python-app/ (app.py, Dockerfile, requirements.txt), nginx/ (index.html, nginx.conf), k8s/ (8 nyers YAML manifest), helm/wlse5uhw/ (Chart.yaml, values.yaml, templates/, README.md), kind-config.yaml, screenshots/, deploy.sh, README.md.

### 1.1. Lokális klaszter és metrics-server

Lokális kind klasztert (k8s-hw) indítottam a kind-config.yaml alapján (30080-as port kivezetve localhostra), majd telepítettem a metrics-servert (--kubelet-insecure-tls patchelve), mert enélkül a kubectl top és a HPA nem kap CPU metrikát.

```bash
kind create cluster --name k8s-hw --config kind-config.yaml
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl patch deployment metrics-server -n kube-system --type=json \
  -p='[{"op": "add", "path": "/spec/template/spec/containers/0/args/-", "value": "--kubelet-insecure-tls"}]'
kind get clusters
kubectl get nodes
kubectl top nodes
```

![Kind klaszter és metrics-server ellenőrzése](screenshots/01-cluster-setup.png)

## 2. Architektúra

![Alkalmazás architektúra diagram](screenshots/architecture-diagram.png)

AI által generált diagram.

Minden komponens a wlse5u namespace-ben fut, a belső kommunikáció Kubernetes Service DNS-en (http://python-backend:8000) keresztül történik, hardcoded Pod IP nélkül.

A kliens a http://localhost:30080 címen éri el az nginx-frontend NodePort Service-t (80 -> 30080), amely az nginx-frontend Podra továbbít. Az Nginx a nginx-config ConfigMapből szolgálja ki a / HTML oldalt, a /api/message, /api/info, /api/compute és /health kéréseket pedig reverse proxyként a python-backend ClusterIP Service-re (8000 -> 5000) küldi.

A python-backend Service elosztja a kéréseket a python-backend Podok (2-5 replika) között, amelyeket a python-hpa (autoscaling/v2, 50% CPU cél) skáláz. A python-load-generator Pod a load-generator-config ConfigMap alapján közvetlenül a python-backend Service /api/compute végpontját terheli, az Nginx megkerülésével.

## 3. Docker image

A python-app/app.py az APP_MODE változó alapján választ módot, így a backend és a load-generator ugyanazt a Docker image-et használja.

APP_MODE=server módban Gunicorn (2 worker, 4 thread) futtatja a Flask szervert az 5000-es porton, így CPU terhelés alatt sem blokkolódik a /health probe. A végpontok: /api/message (JSON üzenet), /api/info (konténer hostname és verzió), /api/compute (prímszámszámítás seconds paraméterrel, max 15 mp), /health (HTTP 200). APP_MODE=load-generator módban a requests és ThreadPoolExecutor segítségével párhuzamos /api/compute kéréseket küld végtelen ciklusban és logolja az eredményeket és hibákat.

A python-app/Dockerfile hivatalos python:3.12-slim alapimage-re épül, és APP_VERSION illetve APP_MESSAGE build argumentumokkal támogatja az újabb verzió (2.0) reprodukálható buildjét. Az 1.0-s image-et kind load paranccsal töltöttem be a klaszterbe (imagePullPolicy: IfNotPresent).

```bash
docker build -t python-homework:1.0 ./python-app
docker images python-homework
kind load docker-image python-homework:1.0 --name k8s-hw
```

![Python 1.0 Docker image build és betöltés](screenshots/02-docker-build-load.png)

## 4. Kubernetes telepítés

### 4.1. Alap erőforrások telepítése

Létrehoztam a wlse5u namespace-t és alkalmaztam a k8s/ alatti nyers manifesteket: python-backend Deployment (2 replika, /health readiness/liveness probe) és ClusterIP Service, nginx-config ConfigMap, valamint nginx-frontend Deployment (subPath mounttal) és NodePort Service. A nginx.conf-ban a Connection "close" header biztosítja, hogy a kérések eloszoljanak a backend replikák között.

```bash
kubectl create namespace wlse5u
kubectl apply -f k8s/python-deployment.yaml -f k8s/python-service.yaml -f k8s/nginx-configmap.yaml -f k8s/nginx-deployment.yaml -f k8s/nginx-service.yaml
kubectl rollout status deployment/python-backend -n wlse5u
kubectl rollout status deployment/nginx-frontend -n wlse5u
kubectl get all,configmap -n wlse5u
```

![Nyers Kubernetes erőforrások telepítése](screenshots/03-k8s-raw-deploy.png)

### 4.2. Nginx frontend

A http://localhost:30080 címen megnyitott, stílus nélküli alap HTML felület a gombokkal és közvetlen API linkekkel.

![Működő Nginx frontend böngészőben](screenshots/04-nginx-frontend-browser.png)

### 4.3. API végpontok és load balancing

A /api/info ismételt hívásakor mindkét futó backend Pod hostname-je (sh7hg és 9wrlx) megjelenik, igazolva a Service load balancingot. A /api/compute?seconds=3 lefutott (3,0 mp, 57874 prím), a /health HTTP 200-at adott.

```bash
curl -s http://localhost:30080/api/message
for i in 1 2 3 4 5 6; do curl -s http://localhost:30080/api/info; echo; done
curl -s "http://localhost:30080/api/compute?seconds=3"
curl -s http://localhost:30080/health
```

![API végpontok és Service load balancing ellenőrzése](screenshots/05-api-endpoints.png)

## 5. Terhelésgenerálás

A load-generator-config ConfigMap adja a kezdeti paramétereket (BACKEND_URL=http://python-backend:8000, REQUEST_INTERVAL=1, COMPUTE_DURATION=5, CONCURRENT_REQUESTS=3), amelyeket a python-load-generator Deployment envFrom segítségével tölt be. Mivel a környezeti változók futó konténerben nem frissülnek maguktól, ConfigMap módosítás után mindig rollout restart szükséges.

```bash
kubectl apply -f k8s/load-generator-configmap.yaml -f k8s/load-generator-deployment.yaml
kubectl rollout status deployment/python-load-generator -n wlse5u
kubectl get configmap load-generator-config -n wlse5u -o jsonpath='{.data}'; echo
```

![Load-generator telepítése és ConfigMap](screenshots/06-load-generator-deploy.png)

A logokon látszik, hogy a load-generator 3 párhuzamos, 5 másodperces számítást küld közvetlenül a két backend Podra, a kubectl top pods pedig mutatja a megnövekedett CPU használatot (412m és 77m a backend Podokon).

```bash
kubectl logs deployment/python-load-generator -n wlse5u --tail=8
kubectl top pods -n wlse5u
kubectl top nodes
```

![Load-generator logok és erőforrás-monitorozás](screenshots/07-load-generator-logs-top.png)

## 6. Erőforrás-menedzsment

Beállított erőforrások: python-backend CPU 100m/500m, RAM 128Mi/256Mi; nginx-frontend CPU 50m/250m, RAM 64Mi/128Mi; python-load-generator CPU 50m/200m, RAM 64Mi/128Mi. A fogyasztást kubectl top pods -n wlse5u és kubectl top nodes parancsokkal ellenőriztem (07-load-generator-logs-top.png).

Elméleti kérdések (5. fejezet):

1. CPU request vs. limit: a request a garantált minimum a Scheduler ütemezéséhez, a limit a felső korlát, amit a konténer nem léphet túl.
2. CPU limit túllépése: a CPU tömöríthető erőforrás, a konténer nem áll le, csak a kernel lelassítja (CPU throttling; high load alatt a backend Podok 447m-464m körül megállnak az 500m limit alatt).
3. Memória limit túllépése: a memória nem tömöríthető, a Linux OOM killer lelövi a folyamatot (OOMKilled, exit 137), majd a kubelet újraindítja.
4. Miért fontos a CPU request a HPA-nak: a HPA az averageUtilization százalékot a CPU requesthez viszonyítva számolja; request nélkül a metrika unknown, nincs skálázás.
5. Melyik komponens fogyasztja a legtöbb CPU-t high load alatt: a python-backend (447m-464m/pod a prímszámítás miatt), míg az nginx 0m, a load-generator 2m.

## 7. HPA

A k8s/python-hpa.yaml (autoscaling/v2) a python-backend Deploymentet skálázza 2 és 5 replika között 50%-os CPU cél mellett. A 100m CPU request miatt az 50% cél Podonként 50m átlagos CPU-t jelent; ennél nagyobb átlag esetén a HPA felfelé skáláz max 5-ig, terhelés csökkenésekor pedig az 5 perces stabilizációs ablak után visszaáll min 2-re.

### 7.1. Alacsony terhelés

Alacsony terheléssel (REQUEST_INTERVAL=30, COMPUTE_DURATION=1, CONCURRENT_REQUESTS=1) telepítve a HPA-t a CPU kihasználtság 16%/50% (Podonként 2m) maradt, a python-backend 2 replikával futott.

```bash
kubectl patch configmap load-generator-config -n wlse5u --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"30","COMPUTE_DURATION":"1","CONCURRENT_REQUESTS":"1"}}'
kubectl rollout restart deployment/python-load-generator -n wlse5u
kubectl apply -f k8s/python-hpa.yaml
kubectl get hpa -n wlse5u
kubectl get pods -l app=python-backend -n wlse5u
kubectl top pods -n wlse5u
```

![Experiment A: Low load és 2 replika](screenshots/08-hpa-exp-a-low.png)

### 7.2. Közepes terhelés

Közepes terhelésre váltva (REQUEST_INTERVAL=3, COMPUTE_DURATION=3, CONCURRENT_REQUESTS=2) és újraindítva a load-generatort a CPU 215%/50%-ra ugrott (164m-248m/pod), és elindult a HPA skálázás.

```bash
kubectl patch configmap load-generator-config -n wlse5u --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"3","COMPUTE_DURATION":"3","CONCURRENT_REQUESTS":"2"}}'
kubectl rollout restart deployment/python-load-generator -n wlse5u
kubectl get hpa -n wlse5u
kubectl top pods -n wlse5u
```

![Medium load kísérlet](screenshots/09-hpa-exp-medium.png)

### 7.3. Magas terhelés és scale-up

Magas terhelésnél (REQUEST_INTERVAL=1, COMPUTE_DURATION=10, CONCURRENT_REQUESTS=10) a CPU 410%/50%-ra emelkedett (mind az 5 Pod 447m-464m között), a HPA 4, majd 5 replikára skálázott. A TooManyReplicas állapot igazolja, hogy nem lépi túl az 5 replikás felső korlátot.

```bash
kubectl patch configmap load-generator-config -n wlse5u --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"1","COMPUTE_DURATION":"10","CONCURRENT_REQUESTS":"10"}}'
kubectl rollout restart deployment/python-load-generator -n wlse5u
kubectl get hpa -n wlse5u
kubectl top pods -n wlse5u
kubectl describe hpa python-hpa -n wlse5u
```

![Experiment B: High load és HPA scale-up max 5 replikára](screenshots/10-hpa-exp-b-high-scaleup.png)

### 7.4. Scale-down

Visszaállítva Low load-ra (30s / 1s / 1) a CPU 17%/50% alá csökkent, majd az 5 perces stabilizációs ablak lejárta után a HPA visszaskálázott 2 replikára (All metrics below target) és ott maradt (TooFewReplicas / minReplicas: 2).

```bash
kubectl patch configmap load-generator-config -n wlse5u --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"30","COMPUTE_DURATION":"1","CONCURRENT_REQUESTS":"1"}}'
kubectl rollout restart deployment/python-load-generator -n wlse5u
kubectl get hpa -n wlse5u
kubectl get pods -n wlse5u
kubectl top pods -n wlse5u
kubectl describe hpa python-hpa -n wlse5u
```

![Experiment C: HPA scale-down vissza 2 replikára](screenshots/11-hpa-exp-c-scaledown.png)

## 8. Hibatűrés és frissítések

### 8.1. Python Pod törlése

A python-backend-7b9875cc5b-9wrlx Pod törlésekor azonnal létrejött a csere-Pod (c74ms), a HPA 2 replikán maradt, a /api/info az Nginx-en keresztül végig elérhető volt és mindkét Podot visszaadta.

```bash
kubectl delete pod python-backend-7b9875cc5b-9wrlx -n wlse5u
kubectl rollout status deployment/python-backend -n wlse5u
kubectl get pods -n wlse5u
kubectl get hpa -n wlse5u
for i in 1 2 3 4; do curl -s http://localhost:30080/api/info; echo; done
```

![Python backend Pod törlése és helyreállása](screenshots/12-fault-python-pod.png)

### 8.2. Nginx Pod törlése

Az nginx-frontend Pod törlése után a Deployment azonnal létrehozta az új Podot (fcnbz), és a frontend újra HTTP 200 OK választ adott.

```bash
kubectl delete pod nginx-frontend-67bf67f8b9-rfqbm -n wlse5u
kubectl rollout status deployment/nginx-frontend -n wlse5u
kubectl get pods -l app=nginx-frontend -n wlse5u
curl -sI --retry 5 --retry-all-errors --retry-delay 1 http://localhost:30080/ | head -n 4
```

![Nginx frontend Pod törlése és helyreállása](screenshots/13-fault-nginx-pod.png)

### 8.3. Elméleti magyarázat

- Deployment: deklaratívan kezeli a kívánt állapotot, a ReplicaSeteket és a rolling update-eket.
- ReplicaSet: folyamatosan fenntartja a kívánt Pod-darabszámot, törléskor újat indít.
- Service: stabil virtuális IP-t és DNS nevet ad a változó Podok elé, csak a Ready Podokra irányít forgalmat.
- Miért nem törik el az alkalmazás Pod törlésekor: a ReplicaSet azonnal pótolja a Podot, a Service pedig frissíti az Endpoints listát.
- Mi történik a HPA replikaszámmal Python Pod törlésekor: a kívánt replikaszám változatlan marad (itt 2), a ReplicaSet visszaállítja a hiányzó példányt.

### 8.4. Nginx ConfigMap frissítés

A nginx-config ConfigMapben módosítottam az index.html-t (ConfigMap Updated v1.1) új image build nélkül, majd a subPath mount miatt újraindítottam az nginx-frontend Deploymentet.

```bash
kubectl create configmap nginx-config --namespace wlse5u \
  --from-file=nginx.conf=./nginx/nginx.conf \
  --from-file=index.html=/tmp/index-updated.html \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl rollout restart deployment/nginx-frontend -n wlse5u
kubectl rollout status deployment/nginx-frontend -n wlse5u
curl -s --retry 5 --retry-all-errors --retry-delay 1 http://localhost:30080/ | grep 'ConfigMap Updated'
```

![Nginx ConfigMap frissítés terminál ellenőrzés](screenshots/14-update-nginx-config.png)

![Nginx ConfigMap frissítés böngészőben](screenshots/15-update-nginx-browser.png)

### 8.5. Python 2.0 rolling update

A Dockerfile build argumentumaival lebuildeltem a python-homework:2.0 image-et (APP_VERSION=2.0, APP_MESSAGE="Hello from Python v2.0!"), betöltöttem a klaszterbe, majd frissítettem a python-backend Deploymentet. A Kubernetes leállásmentesen átállt az új ReplicaSetre (5c4f9b9895, 2/2), a régi 0-ra csökkent, az API már a 2.0-s választ adta.

```bash
docker build --build-arg APP_VERSION=2.0 --build-arg APP_MESSAGE="Hello from Python v2.0!" -t python-homework:2.0 ./python-app
docker images python-homework
kind load docker-image python-homework:2.0 --name k8s-hw
```

![Python 2.0 image build és betöltés](screenshots/16-update-python-2.0-build.png)

```bash
kubectl set image deployment/python-backend python-backend=python-homework:2.0 -n wlse5u
kubectl rollout status deployment/python-backend -n wlse5u
kubectl rollout history deployment/python-backend -n wlse5u
kubectl get rs -l app=python-backend -n wlse5u
curl -s http://localhost:30080/api/message
curl -s http://localhost:30080/api/info
```

![Python 2.0 rolling update ellenőrzése](screenshots/17-update-python-2.0-rollout.png)

### 8.6. Load-generator ConfigMap frissítés

Az értékeket 2s / 4s / 4-re módosítva és újraindítva a load-generatort, a logokban megjelentek az új paraméterek, a backend CPU 351%/50%-ra ugrott, a HPA 4 replikára skálázott.

```bash
kubectl patch configmap load-generator-config -n wlse5u --type merge \
  -p '{"data":{"REQUEST_INTERVAL":"2","COMPUTE_DURATION":"4","CONCURRENT_REQUESTS":"4"}}'
kubectl rollout restart deployment/python-load-generator -n wlse5u
kubectl logs deployment/python-load-generator -n wlse5u --tail=6
kubectl top pods -n wlse5u
kubectl get hpa -n wlse5u
```

![Load-generator ConfigMap frissítése és CPU/HPA hatás](screenshots/18-update-loadgen-config.png)

## 9. Helm

A nyers wlse5u namespace törlése után (kubectl delete namespace wlse5u) mind a 8 erőforrást a helm/wlse5uhw chartba csomagoltam; minden kötelező érték a values.yaml-ből konfigurálható. A ConfigMap változáskori automatikus Pod-frissítést checksum/config annotáció biztosítja, a python-deployment replicas mezője pedig csak kezdeti telepítéskor állítódik be (if .Release.IsInstall), hogy upgrade-kor ne ütközzön a HPA-val. A deploy.sh ellenőrzi a Helmet, lefuttatja a helm upgrade --install ... --create-namespace parancsot és kiírja a státuszt.

### 9.1. Validálás és renderelés

```bash
helm lint ./helm/wlse5uhw
helm template wlse5uhw ./helm/wlse5uhw --namespace wlse5u | grep -E "^(# Source:|kind:|  name:)"
```

![Helm lint és template ellenőrzése](screenshots/19-helm-lint-template.png)

### 9.2. Telepítés és ellenőrzés

```bash
./deploy.sh
```

![Helm telepítés deploy.sh szkripttel](screenshots/20-helm-install.png)

```bash
helm list -n wlse5u
helm status wlse5uhw -n wlse5u
helm get values wlse5uhw -n wlse5u --all
kubectl get all,hpa,configmap -n wlse5u
```

![Helm release vizsgálata: list, status, values, k8s erőforrások](screenshots/21-helm-inspect.png)

### 9.3. Frissítés

A values.yaml-ben a requestInterval értéket 1-ről 5-re módosítottam és újra futtattam a ./deploy.sh-t. A release 2-es revízióra frissült, a ConfigMapben megjelent a REQUEST_INTERVAL: 5 érték, és a load-generator Pod automatikusan újraindult REQUEST_INTERVAL=5.0s beállítással (teszt után visszaállítva 1-re).

```bash
./deploy.sh
helm list -n wlse5u
helm history wlse5uhw -n wlse5u
kubectl get configmap load-generator-config -n wlse5u -o jsonpath='{.data}'; echo
kubectl logs deployment/python-load-generator -n wlse5u | head -n 5
```

![Helm upgrade ellenőrzése](screenshots/22-helm-upgrade.png)

### 9.4. Eltávolítás és újratelepítés

A helm uninstall wlse5uhw -n wlse5u törölte a chart mind a 8 erőforrását (Deploymentek, Service-ek, ConfigMapek, HPA) és a release adatokat. A wlse5u namespace Active állapotban megmaradt, mert a --create-namespace kapcsolóval jött létre, nem chart template-ként. A ./deploy.sh újra gond nélkül telepítette az alkalmazást.

```bash
helm uninstall wlse5uhw -n wlse5u
kubectl wait --for=delete pod --all -n wlse5u --timeout=60s
kubectl get all,hpa,configmap -n wlse5u
kubectl get namespace wlse5u
./deploy.sh
curl -s --retry 5 --retry-all-errors --retry-delay 1 http://localhost:30080/api/message
```

![Helm uninstall és sikeres újratelepítés](screenshots/23-helm-uninstall-redeploy.png)

## 10. Tesztelési eredmények

A 10.1-es pont 16 tesztesetének eredménye:

1. Frontend (/): HTTP 200 HTML oldal (04-nginx-frontend-browser.png).
2. /api/message: JSON válasz (05-api-endpoints.png).
3. /api/info többször: 2 különböző backend hostname, sh7hg és 9wrlx (05-api-endpoints.png).
4. /api/compute: 3,0 mp prímszámítás (05-api-endpoints.png).
5. Backend replikák: 2/2 Running (03-k8s-raw-deploy.png).
6. Erőforrás metrikák: kubectl top nodes/pods működik (01-cluster-setup.png, 07-load-generator-logs-top.png).
7. Terhelés növelése: CPU 215% medium, 410% high load alatt (09-hpa-exp-medium.png, 10-hpa-exp-b-high-scaleup.png).
8. HPA scale-up: 2 -> 4 -> 5, max 5 tartva (10-hpa-exp-b-high-scaleup.png).
9. HPA scale-down: visszaáll 2 replikára (11-hpa-exp-c-scaledown.png).
10. Python Pod törlése: új Pod (c74ms) létrejött, szolgáltatás él (12-fault-python-pod.png).
11. Nginx Pod törlése: új Pod (fcnbz) létrejött, HTTP 200 (13-fault-nginx-pod.png).
12. ConfigMap módosítása: új HTML és load-gen konfig aktív (14-update-nginx-config.png, 15-update-nginx-browser.png, 18-update-loadgen-config.png).
13. Python 2.0 frissítés: rolling update lefutott (16-update-python-2.0-build.png, 17-update-python-2.0-rollout.png).
14. Helm telepítés: ./deploy.sh telepítette az erőforrásokat (19-helm-lint-template.png, 20-helm-install.png, 21-helm-inspect.png).
15. Helm upgrade: values.yaml módosítás érvénybe lépett (22-helm-upgrade.png).
16. Helm uninstall: release törölve, namespace megmaradt, újratelepíthető (23-helm-uninstall-redeploy.png).
