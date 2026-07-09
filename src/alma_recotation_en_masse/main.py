#!/usr/bin/python3
# -*- coding: utf-8 -*-

import os
import sys
import csv
import logging
from chardet import detect
import xml.etree.ElementTree as ET

# --- IMPORTATION DES MODULES INTERNES ---
# On encapsule l'import pour intercepter proprement un problème d'environnement (ex: Poetry mal configuré)
try:
    from alma_recotation_en_masse.logs import init_logs
    from alma_recotation_en_masse.Alma_Apis_Interface import Alma_Apis, Alma_Apis_Records
except ImportError as e:
    print(f"Erreur d'importation : {e}")
    print("Vérifiez la structure de vos fichiers sous src/alma_recotation_en_masse/")
    sys.exit(1)


def get_encoding_type(file_path):
    """Détecte l'encodage binaire d'un fichier (UTF-8, ISO-8859-1, Windows-1252...)
    pour garantir une ouverture sans plantage (UnicodeDecodeError).
    
    Arguments:
        file_path {str} -- Chemin absolu ou relatif du fichier à analyser.
        
    Retourne:
        str -- Le nom de l'encodage détecté (ex: 'utf-8', 'ISO-8859-1').
    """
    with open(file_path, 'rb') as f:
        raw_data = f.read()
    return detect(raw_data)['encoding']


def item_change_location(item, barcode, new_library, new_location, new_call_number, processed_holding_list, multi_call_report, item_data_to_change, log_module):
    """Modifie localement l'arborescence XML d'un exemplaire Alma (Item) avant sa mise à jour.
    Gère également l'attribution en cote alternative si la holding a déjà été traitée avec une autre cote.
    
    Arguments:
        item {Element} -- L'élément XML racine (ElementTree) de l'exemplaire Alma.
        barcode {str} -- Le code-barres de l'exemplaire (pour les logs/rapports d'anomalies).
        new_library {str} -- Le code de la nouvelle bibliothèque de destination (ex: 'SCD').
        new_location {str} -- Le code de la nouvelle localisation (ex: 'MAG').
        new_call_number {str} -- La nouvelle cote cible issue du fichier CSV.
        processed_holding_list {list} -- Liste des IDs des holdings déjà mises à jour durant l'exécution.
        multi_call_report {file} -- Descripteur de fichier ouvert pour consigner les conflits de cotes.
        item_data_to_change {dict} -- Dictionnaire dynamique des colonnes additionnelles (Clé XML: Valeur).
        log_module {Logger} -- L'instance de logger pour tracer l'activité.
        
    Retourne:
        tuple -- (mms_id, holding_id, pid, is_holding_already_processed) pour le chaînage des appels API.
    """
    # Extraction des identifiants pivots requis pour les futures requêtes d'API
    mms_id = item.find(".//mms_id").text
    holding_id = item.find(".//holding_id").text
    pid = item.find(".//pid").text
    
    # Récupération de la cote actuelle stockée au niveau de la holding (si présente dans l'item complet)
    actual_call_elem = item.find(".//holding_data/permanent_call_number")
    actual_call_number = actual_call_elem.text if actual_call_elem is not None else ""

    # Mise à jour des données de localisation si elles sont fournies dans le CSV
    if new_library:
        item.find(".//item_data/library").text = new_library
    if new_location:
        item.find(".//item_data/location").text = new_location
        
    # Réinitialisation systématique des cotes alternatives pour éviter les reliquats d'anciennes configurations
    item.find(".//item_data/alternative_call_number").text = ''
    item.find(".//item_data/alternative_call_number_type").text = ''
    
    # GESTION DES CONFLITS : Si la holding parente a déjà été modifiée par un exemplaire précédent...
    is_holding_already_processed = holding_id in processed_holding_list
    if is_holding_already_processed:
        # ...et que l'exemplaire actuel réclame une cote DIFFERENTE de celle appliquée à la holding
        if new_call_number and new_call_number != actual_call_number:
            log_module.warning(f"Conflit de cote pour le code-barres {barcode} (Holding {holding_id} déjà modifiée). Passage en cote alternative.")
            multi_call_report.write(f"{barcode}\n")
            # On bascule la nouvelle cote au niveau de l'exemplaire (cote alternative) pour ne pas écraser la holding commune
            item.find(".//item_data/alternative_call_number").text = new_call_number

    # SÉCURITÉ API ALMA : L'API 'PUT item' rejette la mise à jour si le sous-bloc en lecture seule <holding_data> est présent.
    # On le supprime de l'arbre local avant l'envoi.
    holding_data = item.find(".//holding_data")
    if holding_data is not None:
        item.remove(holding_data)
        
    # TRAITEMENT DES COLONNES DYNAMIQUES (Champs additionnels à partir de la 5ème colonne du CSV)
    if item_data_to_change:
        for clef, valeur in item_data_to_change.items():
            xpath_path = f".//item_data/{clef}"
            xml_element = item.find(xpath_path)
            
            if xml_element is not None:
                xml_element.text = valeur
                log_module.debug(f" -> XML modifié dynamiquement : {xpath_path} = {valeur}")
            else:
                # Alerte si l'en-tête du CSV ne correspond pas à une balise valide dans <item_data>
                log_module.warning(f" -> Champ Alma '{clef}' introuvable sous <item_data>. Modif ignorée.")
                
    return mms_id, holding_id, pid, is_holding_already_processed


def update_holding_data(holding_xml_str, new_call):
    """Modifie la notice de holding (format MARCXML) pour mettre à jour la cote
    dans la zone 852, sous-champ $$h, et réinitialise l'indicateur de type de cote.
    
    Arguments:
        holding_xml_str {str} -- Le contenu XML brut (chaîne de caractères) renvoyé par le GET holding.
        new_call {str} -- La nouvelle cote textuelle à injecter.
        
    Retourne:
        bytes -- Le XML de la holding modifié, sérialisé sous forme d'octets, prêt pour le PUT API.
    """
    holding_data = ET.fromstring(holding_xml_str)
    
    # Recherche de la zone de localisation 852
    location_field = holding_data.find(".//datafield[@tag='852']")
    if location_field is not None:
        # On force le premier indicateur à 'espacement' pour indiquer un type de cote non spécifié / personnalisé
        location_field.set('ind1', ' ')
        
        # Recherche du sous-champ de la cote ($$h)
        call_subfield = location_field.find("subfield[@code='h']")
        if call_subfield is not None:
            call_subfield.text = new_call
        else:
            # Sécurité : Si le sous-champ $$h n'existe pas (rare), on le crée dynamiquement
            subelem = ET.SubElement(location_field, 'subfield', code='h')
            subelem.text = new_call
            
    return ET.tostring(holding_data)


def main():
    """Point d'entrée principal de l'application (exécutable via Poetry)."""
    # 1. INITIALISATION DU LOGGING
    LOGS_DIR = "/tmp"  # Répertoire cible des logs (A modifier par os.getenv('LOGS_PATH') en prod)
    SERVICE = "Recotation_en_masse"
    
    init_logs(LOGS_DIR, SERVICE, "DEBUG")
    log_module = logging.getLogger(SERVICE)
    log_module.info("=== Le projet de Récotation en Masse a démarré ===")
    
    # 2. RÉCUPÉRATION DES PARAMÈTRES D'ENVIRONNEMENT ET CHEMINS
    API_KEY = os.getenv('EXLIBRIS_API_TEST_BIB_EDIT')
    REGION = 'EU'

    FILE_NAME = 'Ex_a_traiter.csv'
    BASE_NAME = FILE_NAME.replace('.csv', '')
    
    # Définition des chemins de fichiers (Montage VirtualBox / Linux)
    IN_FILE = f'/media/sf_VM_Share/{BASE_NAME}.csv'
    OUT_FILE = f'/media/sf_VM_Share/{BASE_NAME}_Rapport.csv'
    CALL_ERROR_FILE = f'/media/sf_VM_Share/{BASE_NAME}_Anomalies_Cotes.csv'

    # Initialisation de la mémoire des holdings traitées pour optimiser les appels API
    processed_holding_list = []
    
    # Instanciation de l'interface de communication avec les API d'Alma
    alma_api = Alma_Apis_Records.AlmaRecords(apikey=API_KEY, region=REGION, service=SERVICE)

    # Vérification de sécurité : existence du fichier source
    if not os.path.exists(IN_FILE):
        log_module.error(f"Le fichier d'entrée est introuvable : {IN_FILE}")
        sys.exit(1)

    # Détection dynamique de l'encodage pour s'adapter aux exports Excel/Outils externes
    encoding = get_encoding_type(IN_FILE)
    log_module.info(f"Fichier trouvé. Encodage détecté : {encoding}")
    
    try:
        # Ouverture simultanée des flux de lecture et d'écriture des rapports.
        # 'buffering=1' force l'écriture ligne par ligne sur le disque en cas d'interruption du script.
        with open(IN_FILE, 'r', encoding=encoding, newline='') as f, \
             open(OUT_FILE, "w", encoding='utf-8', buffering=1) as report, \
             open(CALL_ERROR_FILE, "w", encoding='utf-8', buffering=1) as multi_call_report:
            
            # Écriture des en-têtes des fichiers de sortie
            report.write("Code-barres\tStatut\tMessage\n")
            multi_call_report.write("code-barres\n")
            
            reader = csv.reader(f, delimiter=';')
            
            # Extraction et nettoyage de la ligne d'en-tête du CSV
            headers = next(reader)
            clean_headers = [h.replace('\r', '').replace('\n', ' ').strip() for h in headers]
            log_module.info(f"En-têtes détectés : {clean_headers}")
            
            compteur_lignes = 0
            
            # Parcours pas à pas du fichier CSV (début à la ligne 2 à cause de l'en-tête)
            for num_ligne, row in enumerate(reader, start=2):
                # Sécurité : ignore les lignes totalement vides ou tronquées
                if not row or len(row) < 2:
                    continue
                
                barcode = row[0].strip()
                
                # Vérification : Y a-t-il au moins une donnée de relocalisation ou de recotation ?
                if not any([row[1].strip(), row[2].strip(), row[3].strip()]):
                    log_module.error(f"{barcode} :: Échec :: Pas de données de relocalisation/recotation fournies")
                    report.write(f"{barcode}\tErreur Fichier\tDonnées absentes (bib/loc/cote)\n")
                    continue
                
                # Assignation des variables de base (Nettoyage des espaces et passage en majuscules pour la cote)
                new_library = row[1].strip()
                new_location = row[2].strip()
                new_call = row[3].strip().upper()

                # EXTRACTION DYNAMIQUE : On récupère les couples (En-tête: Valeur) à partir de la colonne 5
                item_data_to_change = {}
                if len(row) >= 5:
                    for i in range(4, len(row)):
                        if i < len(clean_headers):
                            item_data_to_change[clean_headers[i]] = row[i].strip()

                compteur_lignes += 1
                log_module.info(f"[Ligne {num_ligne}] Code-barres: {barcode} | Cote cible: {new_call}")
                
                # --- ISOLEMENT DU TRAITEMENT PAR LIGNE ---
                # Un bloc try/except interne évite qu'une erreur sur un exemplaire ne bloque tout le fichier.
                try:
                    # Étape 1 : Récupération de l'exemplaire sur Alma via son code-barres
                    status, response = alma_api.get_item_with_barcode(barcode)
                    if status == 'Error':
                        log_module.error(f"{barcode} :: Échec GET item :: {response}")
                        report.write(f"{barcode}\tErreur Retrouve Exemplaire\t{response}\n")
                        continue
                
                    item = ET.fromstring(response)
                    
                    # Étape 2 : Modification de l'arborescence XML en local
                    mms_id, old_holding_id, item_id, is_holding_already_processed = item_change_location(
                        item, barcode, new_library, new_location, new_call, 
                        processed_holding_list, multi_call_report, item_data_to_change, log_module
                    )
            
                    # Étape 3 : Transmission des modifications de l'exemplaire (PUT Item) à Alma
                    set_status, set_response = alma_api.set_item(mms_id, old_holding_id, item_id, ET.tostring(item))
                    if set_status == 'Error':
                        log_module.error(f"{barcode} :: Échec PUT item :: {set_response}")
                        report.write(f"{barcode}\tErreur Mise à jour Exemplaire\t{set_response}\n")
                        continue    
                    
                    # Extraction du holding_id officiel renvoyé par Alma (gère les cas de d'actualisation d'ID)
                    changed_item = ET.fromstring(set_response)
                    holding_id = changed_item.find(".//holding_id").text
                    
                    # Étape 4 : Traitement de la Holding de notice (Mise à jour de la cote 852)
                    if new_call:
                        # OPTIMISATION : On ne modifie la holding que si elle n'a pas déjà été traitée plus tôt
                        if not is_holding_already_processed:
                            # Récupération de la holding (GET)
                            get_holding_status, get_holding_response = alma_api.get_holding(mms_id, holding_id)
                            if get_holding_status == 'Error':
                                log_module.error(f"{holding_id} :: Échec GET holding :: {get_holding_response}")
                                report.write(f"{barcode}\tErreur Retrouve Holding\t{get_holding_response}\n")
                                continue
                            
                            # Modification du MARCXML de la holding
                            changed_holding = update_holding_data(get_holding_response, new_call)
                            
                            # Enregistrement de la holding modifiée (PUT)
                            set_holding_status, set_holding_response = alma_api.set_holding(mms_id, holding_id, changed_holding)
                            if set_holding_status == 'Error':
                                log_module.error(f"{holding_id} :: Échec PUT holding :: {set_holding_response}")
                                report.write(f"{barcode}\tErreur Ecriture Holding\t{set_holding_response}\n")
                                continue
                            
                            log_module.info(f"{holding_id} :: Succès :: La holding a été mise à jour")
                            # Ajout de l'ID à la liste pour bloquer les futurs appels inutiles sur cette holding
                            processed_holding_list.append(holding_id)
                        else:
                            log_module.info(f"{holding_id} :: Info :: Holding déjà mise à jour précédemment. Étape sautée.")
                    
                    # Consignation du succès de la ligne dans le rapport principal
                    report.write(f"{barcode}\tSuccès\tMis à jour avec succès\n")

                except Exception as line_error:
                    # En cas de crash inattendu (ex: XML Alma mal formé), on trace l'erreur et on poursuit
                    log_module.error(f"{barcode} :: Erreur inattendue ligne {num_ligne} :: {line_error}")
                    report.write(f"{barcode}\tErreur Critique Ligne\t{line_error}\n")
                    continue

            log_module.info(f"Traitement terminé. {compteur_lignes} lignes lues.")

    except Exception as e:
        # Erreur globale majeure (ex: impossible d'écrire les fichiers de rapports sur le disque)
        log_module.critical(f"Erreur critique lors de la gestion des fichiers : {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()