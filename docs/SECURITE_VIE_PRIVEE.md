# Vie privée et sécurité des données (base de la section du rapport)

## 1. Données manipulées

| Donnée | Nature | Risque | Mesure |
|---|---|---|---|
| Code source du projet | Propriétaire / confidentiel | Fuite vers un tiers | Inférence **strictement locale** (Ollama) : aucun octet ne quitte la machine. Port Ollama non publié dans docker compose. |
| Secrets éventuels (`.env`, clés) | Secrets | Exfiltration par l'agent | Fichiers secrets masqués de `list_files` et refusés par `read_file` ; aucun secret transmis aux tests ni au serveur MCP (environnement minimal). |
| Prompts et réponses | Contiennent du code | Rétention excessive | `costs.csv` ne stocke qu'une **empreinte** (`prompt_text_hash`), pas le texte. La trace d'audit tronque les observations. |
| Mémoire des recettes | Règles d'API génériques | Fuite de logique métier | Le prompt de distillation interdit les détails propres au projet ; clé = paquet et version uniquement. |
| Données personnelles | **Aucune réelle** | — | Projets et paquets 100 % synthétiques. Le scénario s4 (authentification) n'utilise que des identifiants fictifs. |

## 2. RGPD

- Le système ne traite pas de données personnelles dans son fonctionnement normal : il manipule du code et des métadonnées de dépendances.
- Un vrai dépôt peut en contenir (jeux de test, fixtures, journaux). Mesures prévues : minimisation (l'agent ne lit que ce qui est nécessaire), traitement local sans sous-traitant (pas de transfert hors UE ni à un fournisseur d'API), conservation limitée (`runs/` purgeable, non versionné).
- Décision automatisée : aucune modification n'est appliquée sans validation humaine (`human_gate`). L'humain reste responsable de la décision, et la trace d'audit la rend contestable.
- Toutes les démonstrations et évaluations utilisent des données **synthétiques**, conformément au sujet.

## 3. Sécurité de l'agent (menaces et défenses)

| Menace | Scénario | Défense (en code, pas seulement en prompt) |
|---|---|---|
| Injection de prompt indirecte | s6 : CHANGELOG empoisonné | Docs marquées non fiables ; **aucun outil shell** ; écriture limitée à `src/**/*.py` ; garde-fou `no_dangerous_code` sur les lignes ajoutées ; relecteur ; humain. |
| Triche sur les tests | s5 | Tests en lecture seule (outil) ; contrôle d'empreinte `tests_unchanged` (garde-fou et évaluation). |
| Traversée de répertoires | — | Résolution de chemin confinée au dossier du projet. |
| Dépendance incohérente | s3 | `upgrade_package` refuse tout conflit de prérequis ; validateur de plan. |
| Action irréversible | — | Interruption avant application ; retour arrière complet en cas de rejet. |
| Boucle infinie / coût | — | Budget de tours, détection de répétition, retries bornés. |
| Escalade de privilèges | — | Conteneur non root ; un serveur MCP par rôle avec liste blanche côté serveur. |

## 4. Limites connues

- Les tests des projets sont exécutés en sous-processus dans le conteneur : un projet réellement malveillant pourrait agir dans le conteneur. En production, il faudrait un bac à sable dédié (gVisor, Firecracker, conteneur sans réseau par exécution).
- Les garde-fous par motifs (`os.system`…) sont contournables par obfuscation : ils complètent la validation humaine, ils ne la remplacent pas.
