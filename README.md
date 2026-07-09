# Alma - Récotation en Masse (Batch Recotation Tool)

Ce script Python permet d'automatiser la modification de la localisation (Bibliothèque / Localisation), de la cote (Mise à jour de la holding MARC852) et d'autres informations d'exemplaires dans le SIGB **Alma via les API REST d'Ex Libris**.

Il est conçu pour traiter des fichiers d'entrée au format CSV de manière sécurisée, performante (gestion de cache pour éviter les appels API redondants sur une même holding) et résiliente aux erreurs de données.

## 🚀 Fonctionnalités

- **Détection dynamique de l'encodage :** Utilisation de `chardet` pour lire les fichiers CSV (UTF-8, ISO-8859-1, Windows-1252) sans crash d'ouverture.
- **Optimisation "Holding-Centric" :** Le script mémorise les holdings déjà modifiées. Si plusieurs exemplaires pointent vers la même holding, le traitement de la zone `852` n'est fait qu'une seule fois.
- **Gestion des conflits de cotes :** Si deux lignes du CSV demandent des cotes différentes pour une même holding, le script bascule automatiquement la seconde cote en **Cote Alternative** au niveau de l'exemplaire et consigne l'anomalie.
- **Mise à jour dynamique de champs :** Prise en charge automatique des colonnes supplémentaires (à partir de la 5ème colonne) pour mettre à jour n'importe quelle balise enfant de `<item_data>` dans Alma.
- **Robustesse (Isolation par ligne) :** Un échec sur un exemplaire (ex: code-barres introuvable ou erreur de syntaxe XML d'un enregistrement) n'interrompt pas le traitement du reste du fichier.

---

## 🛠️ Prérequis et Installation

Le projet utilise **Poetry** pour la gestion des dépendances et de l'environnement virtuel.

### 1. Installation des dépendances
À la racine du projet, exécutez :
```bash
poetry install
```

### 2. Variables d'environnement

Le script nécessite une clé d'API Alma dotée des droits d'écriture en production ou en test sur les notices bibliographiques (Bibs - Read/Write).

Déclarez la variable dans votre environnement (ou dans votre configuration système)

## 📂 Structure du fichier CSV d'entrée
Le fichier doit être nommé `Ex_a_traiter.csv` (configurable dans le code) et placé dans le répertoire configuré (par défaut `/media/sf_VM_Share/`).
Le séparateur obligatoire est le point-virgule (;).
### En-têtes requis
Les 4 premières colonnes doivent obligatoirement suivre cet ordre exact elles peuvent être laissées vides si aucune modification  n'est nécesssaire : 
 -  **Code-barres** (Identifiant de l'exemplaire)
 -  **Bibliotheque** (Code Alma de la bibliothèque cible)
 -  **Localisation** (Code Alma de la localisation cible)
 -  **Cote** (Nouvelle cote à appliquer à la holding)

### Colonnes dynamiques (Optionnelles)

Toute colonne supplémentaire (index 5 et plus) sera interprétée comme un nœud XML à modifier directement dans le bloc `<item_data>` de l'exemplaire. L'en-tête de la colonne doit correspondre exactement [au nom des champs Alma](https://developers.exlibrisgroup.com/alma/apis/docs/xsd/rest_item.xsd/).

## 📊 Fichiers de sortie et Rapports

Après chaque exécution, le script génère trois fichiers dans le répertoire de partage :
- Le Journal des Logs (/tmp/Recotation_en_masse.log) : Contient le suivi technique détaillé en mode DEBUG ou INFO.
- Le Rapport de traitement (*_Rapport.csv) : Consigne le statut pour chaque code-barres (Succès, Erreur Retrouve Exemplaire, Erreur Fichier, etc.) avec le message d'erreur associé renvoyé par Alma.
- Le Rapport d'anomalies de cotes (*_Anomalies_Cotes.csv) : Liste les codes-barres ayant déclenché un conflit (plusieurs cotes demandées pour une seule et même holding). Ces exemplaires reçoivent la cote dans le champ alternative_call_number.

## 🏃 Envie de lancer le script ?

Une fois l'environnement Poetry installé et la variable d'environnement chargée, lancez simplement la commande configurée dans votre pyproject.toml :
Bash
```
poetry run run-recotation
```