# wlse5uhw Helm Chart

Helm chart a wlse5u namespace-be telepíthető Nginx + Python alkalmazáshoz, terhelésgenerátorhoz és HPA-hoz.

Erőforrások (templates/): python-deployment, python-service, python-hpa, nginx-deployment, nginx-service, nginx-configmap, load-generator-deployment, load-generator-configmap. A wlse5u namespace a --create-namespace opcióval jön létre.

Főbb values.yaml paraméterek: python (image, replicas: 2, port: 8000, CPU 100m/500m, RAM 128Mi/256Mi), hpa (min: 2, max: 5, CPU 50%), nginx (replicas: 1, nodePort: 30080, CPU 50m/250m, RAM 64Mi/128Mi), loadGenerator (replicas: 1, CPU 50m/200m, RAM 64Mi/128Mi, interval: 1, duration: 5, concurrency: 3).

```bash
helm lint ./helm/wlse5uhw
helm template wlse5uhw ./helm/wlse5uhw --namespace wlse5u
./deploy.sh
helm uninstall wlse5uhw -n wlse5u
```
