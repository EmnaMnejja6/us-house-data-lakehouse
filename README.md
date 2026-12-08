# Agora Infra: Site B

Infrastructure-as-code for **site B** of the two-site Agora project: a
Flask/MySQL voting app running on a **k3s cluster**, behind **HAProxy +
Keepalived**, behind **OPNsense**, connected to site A by an **IPsec** tunnel.
The goal of this phase is to meet and **measure an RTO and an RPO**.

> Status: k3s, local registry and the app are running. HAProxy re-pointing,
> monitoring, replication, backups and failover tests are still to do (see
> [Roadmap](#roadmap)).

---

## 1. Architecture

```
                        Client
                          |  80/443
                     OPNsense (NAT, DNS, IPsec)   <== IPsec ==>  OPNsense (site A)
                          |  LAN 10.15.15.0/24
              VIP 10.15.15.100 (Keepalived)
          +---------------+----------------+
     HAProxy ha1                      HAProxy ha2
     10.15.15.10 (MASTER)             10.15.15.11 (BACKUP)
          +---------------+----------------+
                          |
                   k3s cluster
        cp  10.15.15.20  (control plane + registry)
        web 10.15.15.7   (worker)
        Traefik ingress, Agora pods (x2)
                          |
                 MySQL  db 10.15.15.8  --replication via IPsec--> site A
```

| VM | IP | RAM | Role |
|---|---|---|---|
| OPNsense | 10.15.15.1 (LAN) | 2 GB | Gateway, NAT, port forward, IPsec (installed by hand) |
| ha1 | 10.15.15.10 | 1 GB | HAProxy + Keepalived MASTER |
| ha2 | 10.15.15.11 | 1 GB | HAProxy + Keepalived BACKUP |
| web | 10.15.15.7 | 2 GB | **k3s worker** (the old Nginx/Flask VM is retired) |
| db | 10.15.15.8 | 1 GB | MySQL 8 (primary) |
| cp | 10.15.15.20 | 2 GB, 2 CPU | **k3s control plane** + local image registry |
| VIP | 10.15.15.100 | | Moves between ha1 and ha2 |

Site A uses the same layout on `10.0.2.0/24`. The two LANs must not overlap
and there is no NAT between them.

---

## 2. Repository layout

```
site_b/
├── Vagrantfile                  5 Linux VMs (OPNsense is separate)
├── opnsense/create_vm.sh        creates the OPNsense VM in VirtualBox
├── app/                         Flask app, Dockerfile, SQL schema and seed
└── ansible/
    ├── ansible.cfg
    ├── inventory.ini
    ├── site.yml                 main playbook
    ├── group_vars/all/all.yml   ALL variables (single file)
    └── roles/
        ├── common/              LAN IP, DNS
        ├── mysql/               MySQL 8, database, app user, schema, seed
        ├── webserver/           LEGACY: Nginx + gunicorn on a VM
        ├── haproxy/             HAProxy (TLS on 443, redirect on 80)
        ├── keepalived/          VRRP and the virtual IP
        ├── k3s_server/          k3s control plane
        ├── k3s_agent/           k3s worker
        ├── registry/            registry:2 pod + containerd mirror config
        ├── agora_image/         podman build and push to the local registry
        └── k3s_app/             Secret, Service, Deployment, Ingress
```

The `webserver` role is kept as a fallback to the pre-k3s design. `web` is no
longer in the `[webservers]` group.

---

## 3. Prerequisites

On the laptop: VirtualBox, Vagrant, Ansible (with the `community.mysql`
collection), and the OPNsense ISO.

On OPNsense: LAN `10.15.15.1/24` on the internal network `site_b_lan`, and a
WAN bridged to the host. It must be **running**, because it is the default
gateway of every VM.

---

## 4. Build order

Run everything from `ansible/`.

```bash
# 1. VMs
vagrant up                                    # or one VM: vagrant up site_b_cp
vagrant provision --provision-with route      # default route via OPNsense
vagrant ssh-config                            # copy each Port into inventory.ini

# 2. Base network on every VM
ansible-playbook site.yml --tags network

# 3. Database
ansible-playbook site.yml --tags mysql

# 4. k3s: control plane first, then worker
ansible-playbook site.yml --limit "cp,web" --tags k3s

# 5. Local registry, then the image, then the app
ansible-playbook site.yml --limit "cp,web" --tags registry
ansible-playbook site.yml --limit cp --tags image
ansible-playbook site.yml --limit cp --tags app

# 6. HAProxy + Keepalived
ansible-playbook site.yml --tags haproxy,keepalived
```

The order of the plays inside `site.yml` matters: network, MySQL, k3s server,
k3s worker, registry, image, app, HAProxy/Keepalived. The worker needs the
token from the control plane, and the app needs the image.

### Verify

```bash
vagrant ssh site_b_cp
kubectl get nodes -o wide                    # cp and site-b-web: Ready
kubectl -n kube-system get svc traefik       # EXTERNAL-IP 10.15.15.20,10.15.15.7
kubectl get pods -o wide                     # 2 agora pods Running, one per node
curl -i http://10.15.15.20/health            # 200 ok
curl -s http://10.15.15.20/ | grep poll      # poll list from MySQL
curl -s http://10.15.15.20:30500/v2/agora/tags/list
```

---

## 5. How the pieces work

**k3s.** Installed with `--node-ip`, `--advertise-address` and
`--flannel-iface eth1`. Each VM has a NAT adapter (`192.168.250.x`) and the LAN
adapter (`eth1`), so these flags stop k3s from choosing the NAT address.
Traefik and ServiceLB are kept: Traefik answers on ports 80 and 443 of every
node, so nothing else may listen on those ports on `web` or `cp`.

**Registry.** `registry:2` runs as a pod pinned to `cp`, exposed on NodePort
`30500`, data in `/var/lib/registry`. Every node has
`/etc/rancher/k3s/registries.yaml` mapping the alias `registry.lab` to
`http://10.15.15.20:30500`. Manifests therefore use
`registry.lab/agora:<tag>` and are identical on both sites.

**Image.** `agora_image` installs podman on `cp`, builds from `app/` and pushes
to the registry. It builds only when the tag is missing from the registry.
**Never reuse a tag for different code**: bump `agora_image_tag` (for example
`1.1`) so the Deployment rolls out the new version.

**App.** `k3s_app` writes one manifest into
`/var/lib/rancher/k3s/server/manifests/`, which k3s applies automatically:

- `Secret agora-env`: `SECRET_KEY`, `DB_*`, `SITE_NAME`, from Ansible variables
- `Service` + `Endpoints mysql`: points the in-cluster name `mysql` to the DB VM
- `Deployment agora`: 2 replicas, readiness and liveness on `/health`
- `Service` + `Ingress agora`: Traefik routes `/` to the pods

All replicas share the same `SECRET_KEY`, so a session cookie is valid on any
pod. `/health` is shallow on purpose (no DB call), so a database outage does not
make Kubernetes restart every pod. When measuring downtime, probe `/` and not
`/health`.

---

## 6. Variables

Everything is in `ansible/group_vars/all/all.yml`. Values that differ between
sites and must be agreed with site A:

| Variable | Site B | Note |
|---|---|---|
| LAN / IPs | `10.15.15.x` | Site A uses `10.0.2.x` |
| `vip` | `10.15.15.100` | |
| `mysql_server_id` | `2` | Site A uses `1` |
| `mysql_auto_increment_offset` | `2` | Only needed for two-way writes |
| `registry_alias`, `registry_port` | `registry.lab`, `30500` | Same on both sites |
| `agora_image_tag` | `"1.0"` | Same on both sites, pinned |
| `k3s_version` | `v1.30.5+k3s1` | Same on both sites |

Credentials (`db_password`, `app_secret_key`, `vrrp_password`) are plain text in
`all.yml` for the lab. Move them to Ansible Vault before sharing the repository.

---

## 7. Results so far

| Check | Result |
|---|---|
| k3s nodes | `site-b-cp` and `site-b-web` Ready |
| Registry | `agora:1.0` present, both nodes can pull `registry.lab/agora:1.0` |
| Pods | 2 replicas Running, one per node |
| App | `/` returns the poll list from MySQL through Traefik |
| Pod deletion test | Requests kept returning 200 while a pod was deleted |

---

## 8. Roadmap

1. **HAProxy backend:** replace the single `web1` server with the two k3s nodes
   (`10.15.15.20:80`, `10.15.15.7:80`), keep `option httpchk GET /health`, then
   test `curl -k https://10.15.15.100/`.
2. **OPNsense:** NAT/port forward 80/443 to the VIP, and open 3306 between the
   two LANs for replication.
3. **Monitoring:** Prometheus and Grafana in k3s, `mysqld_exporter` on the DB
   (`Seconds_Behind_Source` is the live RPO), blackbox probe on the VIP.
4. **MySQL replication** primary (site A) to replica (site B) over IPsec, with
   GTID: `log_bin`, `gtid_mode=ON`, `server_id`, replica `read_only`. The
   `mysql_*` variables exist but no task uses them yet.
5. **Backups:** scheduled `mysqldump --single-transaction` on the primary,
   backup plus **automated restore test** on the replica, copy to the other site.
6. **Failover script:** promote the replica, update the `mysql` Endpoints to the
   new DB, redirect clients through OPNsense DNS.
7. **Measure RTO and RPO** (section 9).
8. Optional: Ansible Vault, per-site registry fallback endpoint, deep `/ready`
   probe.

---

## 9. RTO / RPO test plan

Targets to prove (adjust to your own):

| Failure | RTO | RPO |
|---|---|---|
| HAProxy MASTER stops | under 5 s | 0 |
| App pod or k3s worker lost | under 30 s | 0 |
| MySQL primary lost, replica promoted | under 5 min | under 5 s (replication lag) |
| Whole site lost | under 10 min | under 5 s, backups as worst case |

**RTO:** run from a client while causing the failure; RTO is the gap between the
first failure and the first success.

```bash
while true; do
  code=$(curl -sk -o /dev/null -m 1 -w "%{http_code}" https://10.15.15.100/)
  echo "$(date +%T.%N) $code" >> rto.log; sleep 0.5
done
```

**RPO:** run a writer that inserts one timestamped row per second, kill the
primary, promote the replica, then compare the last row on the replica with the
last row the writer saw acknowledged. The gap is the real data loss.

Scenarios: stop HAProxy on ha1; delete an agora pod; power off the worker;
power off the control plane (running pods keep serving, no changes possible);
stop MySQL on the primary and promote; cut the IPsec tunnel and watch the lag
grow; run the backup restore test and time it.

---

## 10. Troubleshooting notes

| Symptom | Cause and fix |
|---|---|
| apt or `curl` fails on a VM, `ping 10.15.15.1` unreachable | OPNsense is off or on the wrong internal network. Start it, or temporarily use `sudo ip route replace default via 192.168.250.2 dev eth0` |
| Ansible: `lan_prefix` undefined | The network block is missing from `all.yml` |
| `/etc/rancher/k3s` missing on the worker | The agent installer does not create it. The `registry` role creates the directory first |
| Pods in `ImagePullBackOff` | Image not pushed yet. Run `--tags image`, then `kubectl rollout restart deployment agora` |
| Pods Running but `/` returns 500 | Look at `kubectl logs deploy/agora`: usually the MySQL user host (use `10.15.15.%`), password mismatch (`update_password: on_create`), or the `mysql` Endpoints |
| Traefik `EXTERNAL-IP` missing the worker | Something else holds port 80 on `web`: `sudo ss -tlnp \| grep ':80'` |
| k3s picked `192.168.250.x` as INTERNAL-IP | `--node-ip` was not applied: run `k3s-uninstall.sh` and re-run the playbook |

---

## 11. Security notes

- `.vagrant/` contains SSH private keys. Add it to `.gitignore`.
- Passwords in `all.yml` are lab values. Use `ansible-vault` for anything shared.
- The seed creates an admin account (`admin` / `AgoraDemo2026!`). Change it
  outside a local demo.
- The registry uses plain HTTP and the Secret file is mode `0600`, root only.
  Acceptable for an isolated lab, not for production.
