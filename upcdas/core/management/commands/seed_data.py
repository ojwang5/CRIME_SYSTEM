"""
Management command to seed the UPCDAS database with Uganda Police data:
  - Regions
  - Districts
  - Police Stations
  - Crime Offences
  - Sample Users
  - Sample Crime Cases
"""
import hashlib
import json
import random
import string
from datetime import date, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Region, District, PoliceStation
from crimes.models import CrimeCategory, Offence, CrimeCase

User = get_user_model()


REGIONS = [
    # Uganda Police policing regions (2024 / ACR 2024 scheme).
    ('Albertine', 'ALB'),
    ('East Aswa', 'ASE'),
    ('West Aswa', 'ASW'),
    ('Bukedi North', 'BKN'),
    ('Bukedi South', 'BKS'),
    ('Busoga East', 'BSE'),
    ('Busoga North', 'BSN'),
    ('East Kyoga', 'EKY'),
    ('Elgon', 'ELG'),
    ('Greater Bushenyi', 'GBS'),
    ('Greater Masaka', 'GMS'),
    ('Katonga', 'KTG'),
    ('Kidepo', 'KDP'),
    ('Kigezi', 'KGZ'),
    ('Kiira', 'KIR'),
    ('KMP East', 'KME'),
    ('KMP North', 'KMN'),
    ('KMP South', 'KMS'),
    ('Mt. Moroto', 'MMR'),
    ('North Kyoga', 'NKY'),
    ('North West Nile', 'NWN'),
    ('Rwenzori East', 'RWE'),
    ('Rwenzori West', 'RWW'),
    ('Rwizi', 'RWZ'),
    ('Savannah', 'SAV'),
    ('Sipi', 'SIP'),
    ('Sezibwa', 'SZW'),
    ('Wamala', 'WML'),
    ('West Nile', 'WNL'),
]

DISTRICTS_BY_REGION = {
    # Aligned to the user-provided "police regions and districts.md" (UPF).
    # KMP divisions span Kampala/Wakiso/Mukono; district polygons are assigned
    # as: KMP South=Kampala, KMP North=Wakiso, KMP East=Mukono.
    'Albertine': ['Buliisa', 'Hoima', 'Hoima City', 'Kagadi', 'Kakumiro', 'Kibaale', 'Kikuube', 'Kiryandongo', 'Masindi'],
    'Rwenzori East': ['Kasese'],
    'Rwenzori West': ['Bundibugyo', 'Bunyangabu', 'Fort Portal City', 'Kabarole', 'Kamwenge', 'Kitagwenda', 'Kyegegwa', 'Kyenjojo', 'Ntoroko'],
    'Kigezi': ['Kabale', 'Kanungu', 'Kisoro', 'Rubanda', 'Rukiga', 'Rukungiri'],
    'Rwizi': ['Ibanda', 'Isingiro', 'Kazo', 'Kiruhura', 'Mbarara', 'Mbarara City', 'Ntungamo', 'Rwampara'],
    'Greater Bushenyi': ['Buhweju', 'Bushenyi', 'Mitooma', 'Rubirizi', 'Sheema'],
    'Greater Masaka': ['Bukomansimbi', 'Kalangala', 'Kalungu', 'Kyotera', 'Lwengo', 'Lyantonde', 'Masaka', 'Masaka City', 'Rakai', 'Sembabule'],
    'Katonga': ['Butambala', 'Gomba', 'Mpigi'],
    'Wamala': ['Kassanda', 'Kiboga', 'Kyankwanzi', 'Mityana', 'Mubende'],
    'Savannah': ['Luwero', 'Nakaseke', 'Nakasongola'],
    'Sezibwa': ['Buikwe', 'Buvuma', 'Kayunga'],
    'KMP East': ['Mukono'],
    'KMP South': ['Kampala'],
    'KMP North': ['Wakiso'],
    'West Nile': ['Arua', 'Arua City', 'Koboko', 'Madi-Okollo', 'Maracha', 'Nebbi', 'Pakwach', 'Terego', 'Zombo'],
    'North West Nile': ['Adjumani', 'Moyo', 'Obongi', 'Yumbe'],
    'East Aswa': ['Agago', 'Kitgum', 'Lamwo', 'Pader'],
    'West Aswa': ['Amuru', 'Gulu', 'Gulu City', 'Nwoya', 'Omoro'],
    'North Kyoga': ['Alebtong', 'Amolatar', 'Apac', 'Dokolo', 'Kole', 'Kwania', 'Lira', 'Lira City', 'Otuke', 'Oyam'],
    'Kidepo': ['Abim', 'Kaabong', 'Karenga', 'Kotido'],
    'Mt. Moroto': ['Amudat', 'Moroto', 'Nabilatuk', 'Nakapiripirit', 'Napak'],
    'East Kyoga': ['Amuria', 'Bukedea', 'Kaberamaido', 'Kalaki', 'Kapelebyong', 'Katakwi', 'Kumi', 'Ngora', 'Serere', 'Soroti', 'Soroti City'],
    'Sipi': ['Bukwo', 'Kapchorwa', 'Kween'],
    'Elgon': ['Bududa', 'Bulambuli', 'Manafwa', 'Mbale', 'Mbale City', 'Namisindwa', 'Sironko'],
    'Bukedi South': ['Busia', 'Butaleja', 'Tororo'],
    'Bukedi North': ['Budaka', 'Butebo', 'Kibuku', 'Pallisa'],
    'Busoga East': ['Bugiri', 'Bugweri', 'Iganga', 'Mayuge', 'Namayingo', 'Namutumba'],
    'Busoga North': ['Buyende', 'Kaliro', 'Kamuli', 'Luuka'],
    'Kiira': ['Jinja', 'Jinja City'],
}

# The local boundary file contains every district and city authority. These
# mappings let the seeder cover the whole country without a hand-maintained
# coordinate table, while keeping each district inside its real police region.
DISTRICT_ALIASES = {
    'Sembabule': 'Ssembabule',
    'Luweero': 'Luwero',
    'Kampala City': 'Kampala',
}

# Fallback for districts not explicitly listed in DISTRICTS_BY_REGION.
# Mapped to the 2024 UPF policing regions.
SUBREGION_TO_REGION = {
    'Acholi': 'East Aswa',
    'Ankole': 'Rwizi',
    'Buganda': 'Sezibwa',
    'Bugisu': 'Elgon',
    'Bukedi': 'Bukedi South',
    'Bunyoro': 'Albertine',
    'Busoga': 'Busoga East',
    'Kampala': 'KMP South',
    'Karamoja': 'Mt. Moroto',
    'Kigezi': 'Kigezi',
    'Lango': 'North Kyoga',
    'Madi': 'North West Nile',
    'Rwenzori': 'Rwenzori East',
    'Sebei': 'Sipi',
    'Teso': 'East Kyoga',
    'Tooro': 'Rwenzori West',
    'West Nile': 'West Nile',
}

# Districts that belong to the Kidepo policing region in the 2024 scheme.
KIDEPO_DISTRICTS = {'Abim', 'Kaabong', 'Karenga', 'Kotido'}

# City divisions and large municipal policing areas. These become real
# divisional stations, so the map and reports show division-level detail.
DIVISIONS_BY_DISTRICT = {
    'Kampala': ['Central', 'Kawempe', 'Makindye', 'Nakawa', 'Rubaga'],
    'Wakiso': ['Entebbe', 'Kira', 'Nansana', 'Ssabagabo'],
    'Mukono': ['Mukono Central', 'Nakifuma', 'Nakisunga'],
    'Jinja': ['Jinja Central', 'Kakira', 'Buwenge'],
    'Mbarara': ['Kakoba', 'Kamukuzi', 'Nyamitanga'],
    'Gulu': ['Layibi', 'Laroo', 'Pece'],
    'Lira': ['Adyel', 'Ojwina', 'Railways'],
    'Mbale': ['Industrial', 'Northern', 'Wanale'],
    'Masaka': ['Nyendo', 'Katwe', 'Kimaanya'],
    'Kabarole': ['Fort Portal Central', 'Mugusu', 'Kicwamba'],
    'Arua': ['Arua Central', 'Adumi', 'Ociba'],
    'Soroti': ['Soroti Central', 'Moru', 'Eastern'],
    'Hoima': ['Hoima Central', 'Kahoora', 'Kigorobya'],
    'Tororo': ['Tororo Central', 'Malaba', 'Nagongera'],
    'Kasese': ['Kasese Central', 'Hima', 'Rukoki'],
    'Kitgum': ['Kitgum Central', 'Pager', 'Namokora'],
    'Moroto': ['Moroto Central', 'Katikekile', 'Rupa'],
    'Nakapiripirit': ['Nakapiripirit Central', 'Namalu', 'Lorengedwat'],
    'Kamuli': ['Kamuli Central', 'Balawoli', 'Namasagali'],
    'Iganga': ['Iganga Central', 'Nakalama', 'Bulamagi'],
    'Luweero': ['Luweero Central', 'Bamunanika', 'Zirobwe'],
    'Mityana': ['Mityana Central', 'Busunju', 'Ssekanyonyi'],
    'Mubende': ['Mubende Central', 'Kassanda', 'Kitenga'],
    'Kyegegwa': ['Kyegegwa Central', 'Hapuuyo', 'Ruyonza'],
    'Kyenjojo': ['Kyenjojo Central', 'Kihuura', 'Nyantungo'],
    'Kamwenge': ['Kamwenge Central', 'Kicheche', 'Nkoma'],
    'Rukungiri': ['Rukungiri Central', 'Nyakishenyi', 'Buyanja'],
    'Kabale': ['Kabale Central', 'Kyanamira', 'Rubaya'],
    'Bushenyi': ['Bushenyi Central', 'Ishaka', 'Ruhumuro'],
    'Ntungamo': ['Ntungamo Central', 'Rwashamaire', 'Kajara'],
    'Apac': ['Apac Central', 'Ibuje', 'Aduku'],
    'Dokolo': ['Dokolo Central', 'Kangai', 'Kwera'],
    'Nebbi': ['Nebbi Central', 'Padyere', 'Atego'],
    'Adjumani': ['Adjumani Central', 'Dzaipi', 'Pakele'],
    'Yumbe': ['Yumbe Central', 'Apo', 'Romogi'],
    'Moyo': ['Moyo Central', 'Metu', 'Lefori'],
}

DISTRICT_WEIGHTS = {
    'Kampala': 18, 'Wakiso': 12, 'Mukono': 8, 'Jinja': 6, 'Mbarara': 6,
    'Gulu': 6, 'Lira': 5, 'Mbale': 5, 'Masaka': 4, 'Arua': 4,
    'Hoima': 4, 'Fort Portal': 4, 'Kasese': 3, 'Soroti': 3, 'Tororo': 3,
    'Mityana': 2, 'Mubende': 2, 'Entebbe': 3, 'Kira': 3, 'Nansana': 3,
    'Kabale': 2, 'Rukungiri': 2, 'Bushenyi': 2, 'Ntungamo': 2,
    'Kitgum': 2, 'Moroto': 2, 'Adjumani': 2, 'Yumbe': 2, 'Nebbi': 2,
}

# Uganda Police APP 111 "Crime by Crime" catalogue.  The 13 section headings
# below are the broad offences used by the Annual Crime Report, and each
# section holds the specific crimes (categories) exactly as they appear on the
# return.  Keeping this order lets the UI reproduce the official layout.
CATEGORIES = [
    ('Homicides', 'APP01', 'critical'),
    ('Economic Crimes', 'APP02', 'high'),
    ('Sex-related Offences', 'APP03', 'critical'),
    ('Child-related Offences', 'APP04', 'critical'),
    ('Breakings', 'APP05', 'high'),
    ('Thefts', 'APP06', 'medium'),
    ('Robberies', 'APP07', 'critical'),
    ('Assaults', 'APP08', 'high'),
    ('Other Crimes in General', 'APP09', 'high'),
    ('Terrorism', 'APP10', 'critical'),
    ('Political/Media Offences', 'APP11', 'high'),
    ('Narcotics/Drugs', 'APP12', 'high'),
    ('Other Laws', 'APP13', 'medium'),
]

# Specific crimes under each APP 111 section.  The second value is the law
# normally cited when the case is charged.
OFFENCES_BY_CATEGORY = {
    'Homicides': [
        ('Murder by Shooting', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Mob Action', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Poisoning', 'Penal Code Act Cap 120 S.188'),
        ('Murder Aggravated Domestic Violence', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Arson', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Strangulation', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Hacking', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Stabbing', 'Penal Code Act Cap 120 S.188'),
        ('Murder by Blunt Object', 'Penal Code Act Cap 120 S.188'),
        ('Murder through Assault', 'Penal Code Act Cap 120 S.188'),
        ('Ritual Murders', 'Penal Code Act Cap 120 S.188'),
    ],
    'Economic Crimes': [
        ('Embezzlement', 'Anti-Corruption Act 2009 S.19'),
        ('Causing Financial Losses', 'Anti-Corruption Act 2009 S.20'),
        ('Abuse of office', 'Anti-Corruption Act 2009 S.5'),
        ('Corruption', 'Anti-Corruption Act 2009 S.2'),
        ('Counterfeiting', 'Penal Code Act Cap 120 S.346'),
        ('Forgeries & Uttering of Documents', 'Penal Code Act Cap 120 S.342'),
        ('Issuing False Cheques', 'Penal Code Act Cap 120 S.316'),
        ('Bank and Other Corporate Fraud', 'Companies Act 2012 / Penal Code Act'),
        ('Obtaining By False Pretences', 'Penal Code Act Cap 120 S.305'),
        ('Cyber (Computer) crimes', 'Computer Misuse Act 2011 S.12'),
        ('Land Fraud', 'Land Act Cap 227 S.90'),
        ('Other Economic crimes', 'Penal Code Act Cap 120'),
    ],
    'Sex-related Offences': [
        ('Rape', 'Penal Code Act Cap 120 S.123'),
        ('Aggravated Defilement', 'Penal Code Act Cap 120 S.129'),
        ('Defilement', 'Penal Code Act Cap 120 S.129'),
        ('Indecent Assault', 'Penal Code Act Cap 120 S.128'),
        ('Incest', 'Penal Code Act Cap 120 S.146'),
        ('Unnatural Offences', 'Penal Code Act Cap 120 S.145'),
    ],
    'Child-related Offences': [
        ('Child Neglect', 'Children Act Cap 59 S.7'),
        ('Child Desertion', 'Children Act Cap 59 S.7'),
        ('Child Stealing', 'Penal Code Act Cap 120 S.232'),
        ('Child Trafficking', 'Anti-Trafficking in Persons Act 2009 S.3'),
        ('Child Abduction/Kidnap', 'Penal Code Act Cap 120 S.237'),
        ('Child Disappearing/Missing', 'Children Act Cap 59'),
        ('Child Abuse or Torture', 'Children Act Cap 59 S.7'),
        ('Infanticide', 'Penal Code Act Cap 120 S.198'),
        ('Desertion', 'Penal Code Act Cap 120 S.233'),
    ],
    'Breakings': [
        ('Burglaries', 'Penal Code Act Cap 120 S.295'),
        ('House Breakings', 'Penal Code Act Cap 120 S.296'),
        ('Shop Breaking', 'Penal Code Act Cap 120 S.298'),
        ('Office Breaking', 'Penal Code Act Cap 120 S.298'),
        ('Other Breakings', 'Penal Code Act Cap 120 S.299'),
    ],
    'Thefts': [
        ('Theft of Motor Vehicles', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Motorcycles', 'Penal Code Act Cap 120 S.254'),
        ('Theft from Motor Vehicles (Spares)', 'Penal Code Act Cap 120 S.254'),
        ('Theft from Motor Vehicles (Property)', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Bicycles', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Computers (Laptops)', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Mobile Phones', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Bank Cash in Transit', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Cash', 'Penal Code Act Cap 120 S.254'),
        ('Cattle Stealing', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Telecom/Electrical & Communication Items', 'Penal Code Act Cap 120 S.254'),
        ('Theft of Railway Sleepers/Material', 'Penal Code Act Cap 120 S.254'),
        ('Receiving & Retaining (Stolen Property)', 'Penal Code Act Cap 120 S.313'),
        ('Theft (Property Snatching – Bags, Necklaces, etc.)', 'Penal Code Act Cap 120 S.254'),
        ('Theft of all kinds (General)', 'Penal Code Act Cap 120 S.254'),
    ],
    'Robberies': [
        ('Aggravated Robbery (Motorcycles)', 'Penal Code Act Cap 120 S.286'),
        ('Aggravated Robbery (Motor Vehicles)', 'Penal Code Act Cap 120 S.286'),
        ('Aggravated Robbery (Cash)', 'Penal Code Act Cap 120 S.286'),
        ('Aggravated Robbery (general)', 'Penal Code Act Cap 120 S.286'),
        ('Cattle Rustling', 'Penal Code Act Cap 120 S.286'),
        ('Simple Robbery (general)', 'Penal Code Act Cap 120 S.285'),
    ],
    'Assaults': [
        ('Aggravated Assault (Acid cases)', 'Penal Code Act Cap 120 S.216'),
        ('Aggravated Assaults (general)', 'Penal Code Act Cap 120 S.229'),
        ('Common Assault', 'Penal Code Act Cap 120 S.228'),
    ],
    'Other Crimes in General': [
        ('Threatening Violence', 'Penal Code Act Cap 120 S.82'),
        ('Missing/Disappearance of persons', 'Police Standing Order'),
        ('Human Trafficking', 'Anti-Trafficking in Persons Act 2009 S.3'),
        ('Abduction/kidnap (General)', 'Penal Code Act Cap 120 S.237'),
        ('Arson (General)', 'Penal Code Act Cap 120 S.327'),
        ('Malicious Damage to Property', 'Penal Code Act Cap 120 S.335'),
        ('Malicious Damage to School/Govt Property', 'Penal Code Act Cap 120 S.335'),
        ('Escapes from Lawful Custody', 'Penal Code Act Cap 120 S.124'),
        ('Rescues from Lawful Custody', 'Penal Code Act Cap 120 S.125'),
        ('Examination Leakage and Stealing', 'Penal Code Act Cap 120 S.298'),
        ('Piracy', 'Penal Code Act Cap 120'),
        ('Criminal Trespass', 'Penal Code Act Cap 120 S.302'),
        ('Domestic Violence', 'Domestic Violence Act 2010 S.4'),
        ('Attempted Suicide', 'Penal Code Act Cap 120 S.210'),
        ('Attempted Killing (by shooting)', 'Penal Code Act Cap 120 S.204'),
        ('Attempted Killing (other than shooting)', 'Penal Code Act Cap 120 S.204'),
        ('Other Penal Code Offences (not categorised)', 'Penal Code Act Cap 120'),
    ],
    'Terrorism': [
        ('Terrorism', 'Anti-Terrorism Act 2002 S.7'),
        ('Death By CBRN (Chemical, Nuclear, Biological, Radiological Weapons)',
         'Anti-Terrorism Act 2002 / CBRN Regulations'),
    ],
    'Political/Media Offences': [
        ('Incitement to Violence', 'Penal Code Act Cap 120 S.51'),
        ('Promoting Sectarianism', 'Penal Code Act Cap 120 S.41'),
        ('Election Offences', 'Electoral Commission Act 2005'),
        ('Treason', 'Penal Code Act Cap 120 S.23'),
    ],
    'Narcotics/Drugs': [
        ('Heroin', 'Narcotic Drugs Act 2015 S.4'),
        ('Cocaine', 'Narcotic Drugs Act 2015 S.4'),
        ('Herbal Cannabis', 'Narcotic Drugs Act 2015 S.4'),
        ('Cannabis (plants destroyed) cases', 'Narcotic Drugs Act 2015 S.4'),
        ('Other Narcotics (general)', 'Narcotic Drugs Act 2015 S.4'),
    ],
    'Other Laws': [
        ('Immigration Act', 'Immigration Act 2009'),
        ('NEMA', 'National Environment Act 2019'),
        ('Fish and Crocodiles Act', 'Fish and Crocodiles Act Cap 200'),
        ('Firearms Act', 'Firearms Act Cap 299'),
        ('Enguli Act', 'Enguli Act Cap 86'),
        ('Local Government Act', 'Local Government Act Cap 243'),
    ],
}

PROPERTY_CATEGORIES = {
    'Thefts', 'Robberies', 'Breakings', 'Economic Crimes',
    'Other Crimes in General',
}

# Relative frequency used to shape demonstration cases.  The figures follow
# the volume of cases reported in the APP 111 return, so common crimes such as
# theft and assault dominate while terrorism stays rare.
OFFENCE_WEIGHTS = {
    # Homicides
    'Murder by Shooting': 279, 'Murder by Mob Action': 953,
    'Murder by Poisoning': 117, 'Murder Aggravated Domestic Violence': 297,
    'Murder by Arson': 67, 'Murder by Strangulation': 379,
    'Murder by Hacking': 231, 'Murder by Stabbing': 221,
    'Murder by Blunt Object': 342, 'Murder through Assault': 1085,
    'Ritual Murders': 72,
    # Economic crimes
    'Embezzlement': 128, 'Causing Financial Losses': 61,
    'Abuse of office': 37, 'Corruption': 140, 'Counterfeiting': 388,
    'Forgeries & Uttering of Documents': 804, 'Issuing False Cheques': 185,
    'Bank and Other Corporate Fraud': 82, 'Obtaining By False Pretences': 10652,
    'Cyber (Computer) crimes': 286, 'Land Fraud': 347, 'Other Economic crimes': 182,
    # Sex-related offences
    'Rape': 1623, 'Aggravated Defilement': 3620, 'Defilement': 8960,
    'Indecent Assault': 355, 'Incest': 52, 'Unnatural Offences': 83,
    # Child-related offences
    'Child Neglect': 420, 'Child Desertion': 210, 'Child Stealing': 130,
    'Child Trafficking': 180, 'Child Abduction/Kidnap': 240,
    'Child Disappearing/Missing': 160, 'Child Abuse or Torture': 350,
    'Infanticide': 95, 'Desertion': 90,
    # Breakings
    'Burglaries': 3900, 'House Breakings': 6800, 'Shop Breaking': 2100,
    'Office Breaking': 700, 'Other Breakings': 1744,
    # Thefts
    'Theft of Motor Vehicles': 1091, 'Theft of Motorcycles': 5675,
    'Theft from Motor Vehicles (Spares)': 1166,
    'Theft from Motor Vehicles (Property)': 558, 'Theft of Bicycles': 798,
    'Theft of Computers (Laptops)': 455, 'Theft of Mobile Phones': 6936,
    'Theft of Bank Cash in Transit': 25, 'Theft of Cash': 6000,
    'Cattle Stealing': 2500,
    'Theft of Telecom/Electrical & Communication Items': 1800,
    'Theft of Railway Sleepers/Material': 90,
    'Receiving & Retaining (Stolen Property)': 1400,
    'Theft (Property Snatching – Bags, Necklaces, etc.)': 2200,
    'Theft of all kinds (General)': 18000,
    # Robberies
    'Aggravated Robbery (Motorcycles)': 1400,
    'Aggravated Robbery (Motor Vehicles)': 350,
    'Aggravated Robbery (Cash)': 900, 'Aggravated Robbery (general)': 6500,
    'Cattle Rustling': 700, 'Simple Robbery (general)': 5500,
    # Assaults
    'Aggravated Assault (Acid cases)': 60,
    'Aggravated Assaults (general)': 26124, 'Common Assault': 32641,
    # Other crimes in general
    'Threatening Violence': 10345, 'Missing/Disappearance of persons': 1053,
    'Human Trafficking': 668, 'Abduction/kidnap (General)': 242,
    'Arson (General)': 1747, 'Malicious Damage to Property': 7438,
    'Malicious Damage to School/Govt Property': 149,
    'Escapes from Lawful Custody': 380, 'Rescues from Lawful Custody': 60,
    'Examination Leakage and Stealing': 27, 'Piracy': 64,
    'Criminal Trespass': 2200, 'Domestic Violence': 8900,
    'Attempted Suicide': 235,
    'Attempted Killing (by shooting)': 180,
    'Attempted Killing (other than shooting)': 420,
    'Other Penal Code Offences (not categorised)': 3200,
    # Terrorism
    'Terrorism': 30,
    'Death By CBRN (Chemical, Nuclear, Biological, Radiological Weapons)': 3,
    # Political / media
    'Incitement to Violence': 120, 'Promoting Sectarianism': 60,
    'Election Offences': 220, 'Treason': 15,
    # Narcotics
    'Heroin': 180, 'Cocaine': 140, 'Herbal Cannabis': 4500,
    'Cannabis (plants destroyed) cases': 900, 'Other Narcotics (general)': 1200,
    # Other laws
    'Immigration Act': 1800, 'NEMA': 600, 'Fish and Crocodiles Act': 250,
    'Firearms Act': 900, 'Enguli Act': 300, 'Local Government Act': 380,
}

DEFAULT_OFFENCE_WEIGHT = 40

# Section-level weights keep every section present in a 12,000-case sample
# while still reflecting the real mix of crime in Uganda.
SECTION_WEIGHTS = {
    'Homicides': 6,
    'Economic Crimes': 9,
    'Sex-related Offences': 10,
    'Child-related Offences': 5,
    'Breakings': 10,
    'Thefts': 18,
    'Robberies': 9,
    'Assaults': 13,
    'Other Crimes in General': 11,
    'Terrorism': 1,
    'Political/Media Offences': 1,
    'Narcotics/Drugs': 5,
    'Other Laws': 2,
}

# Weapons are normally inferred from the specific crime rather than the whole
# section (for example murder by shooting versus murder by poisoning).
OFFENCE_WEAPON_OVERRIDES = {
    'Murder by Shooting': 'firearm',
    'Murder by Arson': 'explosive',
    'Murder by Stabbing': 'blade',
    'Murder by Hacking': 'blade',
    'Murder by Blunt Object': 'blunt',
    'Murder by Strangulation': 'none',
    'Murder by Poisoning': 'other',
    'Aggravated Assault (Acid cases)': 'other',
    'Attempted Killing (by shooting)': 'firearm',
    'Arson (General)': 'explosive',
    'Terrorism': 'explosive',
    'Death By CBRN (Chemical, Nuclear, Biological, Radiological Weapons)': 'explosive',
    'Firearms Act': 'firearm',
    'Aggravated Robbery (Motorcycles)': 'firearm',
    'Aggravated Robbery (Motor Vehicles)': 'firearm',
    'Aggravated Robbery (Cash)': 'firearm',
    'Aggravated Robbery (general)': 'firearm',
    'Cattle Rustling': 'firearm',
}

# How the existing ad-hoc catalogue should be migrated to APP 111.  The first
# value is the target section and the second the target specific crime.
LEGACY_REMAP = {
    'Homicide': ('Homicides', 'Murder through Assault'),
    'Murder': ('Homicides', 'Murder by Shooting'),
    'Aggravated Robbery': ('Robberies', 'Aggravated Robbery (general)'),
    'Simple Robbery': ('Robberies', 'Simple Robbery (general)'),
    'Defilement': ('Sex-related Offences', 'Defilement'),
    'Rape': ('Sex-related Offences', 'Rape'),
    'Domestic Violence': ('Other Crimes in General', 'Domestic Violence'),
    'Burglary': ('Breakings', 'Burglaries'),
    'Theft': ('Thefts', 'Theft of all kinds (General)'),
    'Motor Vehicle Theft': ('Thefts', 'Theft of Motor Vehicles'),
    'Human Trafficking': ('Other Crimes in General', 'Human Trafficking'),
    'Corruption': ('Economic Crimes', 'Corruption'),
    'Cyber Crime': ('Economic Crimes', 'Cyber (Computer) crimes'),
    'Drug Abuse': ('Narcotics/Drugs', 'Other Narcotics (general)'),
    'Economic Crime': ('Economic Crimes', 'Other Economic crimes'),
    'Land Fraud': ('Economic Crimes', 'Land Fraud'),
    'Terrorism': ('Terrorism', 'Terrorism'),
    'Wildlife Crime': ('Other Laws', 'NEMA'),
    'Child Abuse': ('Child-related Offences', 'Child Abuse or Torture'),
    'Missing Persons': ('Other Crimes in General', 'Missing/Disappearance of persons'),
    'Traffic Offence': (
        'Other Crimes in General',
        'Other Penal Code Offences (not categorised)',
    ),
    'Arson': ('Other Crimes in General', 'Arson (General)'),
    'Fraud': ('Economic Crimes', 'Obtaining By False Pretences'),
    'Assault': ('Assaults', 'Common Assault'),
    'Kidnapping': ('Other Crimes in General', 'Abduction/kidnap (General)'),
}

PROPERTY_LOST = [
    'Cash and mobile phone', 'Motorcycle', 'Laptop and documents',
    'Shop stock', 'Television and household items', 'Livestock',
    'Construction materials', 'Vehicle spare parts', 'Jewellery and cash',
]
VICTIM_OCCUPATIONS = [
    'Trader', 'Boda boda rider', 'Teacher', 'Farmer', 'Civil servant',
    'Student', 'Shopkeeper', 'Mechanic', 'Nurse', 'Driver', 'Casual labourer',
    'Business owner', 'Security guard', 'Tailor', 'Carpenter',
]


VICTIM_NAMES = [
    'John Okello', 'Mary Nakato', 'James Muwanga', 'Sarah Auma', 'David Kiprotich',
    'Grace Namukasa', 'Peter Opiyo', 'Agnes Namutebi', 'Robert Kato', 'Esther Akello',
    'Samuel Wasswa', 'Judith Nakiganda', 'Paul Mugisha', 'Rose Atim', 'Moses Ssali',
    'Jennifer Zawedde', 'Francis Odeke', 'Christine Nalwoga', 'Charles Tumwine', 'Ann Aber',
]

SUSPECT_NAMES = [
    'Patrick Oryema', 'James Lubega', 'Michael Otim', 'Joseph Byaruhanga',
    'Stephen Onzima', 'Richard Wamala', 'Denis Okot', 'Brian Ssekandi',
    'Sarah Namutebi', 'Alex Tumusiime', 'Fred Kaggwa', 'Ivan Odongo',
    'Robert Kato', 'Daniel Mugisha', 'Peter Akena', 'Samuel Okello',
    'Grace Atim', 'Moses Kirya', 'Harriet Nabirye', 'Paul Wanyama',
    'Isaac Muwanga', 'Tony Akello', 'Simon Byamukama', 'Emmanuel Opio',
    'Christine Auma', 'Vincent Kigozi', 'David Ojok', 'Andrew Kyaligonza',
    'Julius Ekwaro', 'Benard Mwesigwa', 'Joel Ochieng', 'Ronald Ssentongo',
    'Aggrey Baguma', 'Kevin Ocen', 'Eric Mubiru', 'Hassan Ssemwogerere',
    'Mohamed Kalule', 'Sulaiman Waiswa', 'Agnes Kembabazi', 'Prossy Nakato',
    'Josephine Achieng', 'Wilson Kamya', 'Geoffrey Lutaaya', 'Martin Okurut',
    'Edward Malinga', 'Charles Wandera', 'Isaac Ochola', 'Ali Mafabi',
    'Unknown Male', 'Unknown Female', 'Unknown',
]

# One-off suspects. Many cases involve a person who is not seen again, which
# gives the repeat-offender model both repeat and first-time examples.
CASUAL_FIRST_NAMES = [
    'Abel', 'Adrian', 'Aisha', 'Alice', 'Amos', 'Angela', 'Arthur', 'Barbara',
    'Brenda', 'Caleb', 'Catherine', 'Clifford', 'Constance', 'Cyrus', 'Deborah',
    'Doreen', 'Edgar', 'Elias', 'Eunice', 'Fiona', 'Florence', 'Gerald', 'Gloria',
    'Herbert', 'Hilda', 'Humphrey', 'Irene', 'Jackline', 'Jacob', 'Janet',
    'Jasper', 'Joan', 'Kenneth', 'Lillian', 'Lydia', 'Martha', 'Maurice',
    'Mercy', 'Nelson', 'Norah', 'Oliver', 'Patience', 'Peninah', 'Philip',
    'Rachael', 'Raymond', 'Rebecca', 'Reuben', 'Rhoda', 'Ruth', 'Sandra',
    'Silas', 'Stella', 'Susan', 'Timothy', 'Viola', 'Walter', 'Winnie',
    'Yusuf', 'Zachariah',
]
CASUAL_LAST_NAMES = [
    'Acen', 'Achieng', 'Ainembabazi', 'Ajok', 'Akello', 'Alupo', 'Amanya',
    'Amuge', 'Anyango', 'Atim', 'Ayebare', 'Babirye', 'Bagenda', 'Bwambale',
    'Byaruhanga', 'Chelangat', 'Ebong', 'Ejang', 'Ekwaro', 'Kabuye', 'Kagimu',
    'Kamau', 'Kansiime', 'Kato', 'Kembabazi', 'Kirabo', 'Kizza', 'Kyeyune',
    'Lubega', 'Lutaaya', 'Mugisha', 'Mukasa', 'Musinguzi', 'Nabirye', 'Nabukeera',
    'Nakabugo', 'Nakato', 'Nalubega', 'Namubiru', 'Nankya', 'Nsubuga', 'Ochieng',
    'Odongo', 'Ogwang', 'Okello', 'Okumu', 'Olum', 'Onyango', 'Opio', 'Ouma',
    'Sabiti', 'Ssemakula', 'Sserwadda', 'Tumwine', 'Waiswa', 'Wamala',
]
CASUAL_SUSPECTS = [
    f'{first} {last}'
    for first in CASUAL_FIRST_NAMES
    for last in CASUAL_LAST_NAMES
]

# Offence-specific behaviour. Hours drive the time-of-day model; the modus
# operandi phrases give the linkage model something realistic to compare.
CATEGORY_PROFILES = {
    'Homicides': {'hours': [19, 20, 21, 22, 23, 0, 1], 'weapon': 'blade',
                  'mo': ['body found in a drainage channel', 'assault during a bar dispute',
                         'attacked while walking home alone', 'repeated blows to the head',
                         'body dumped near the swamp', 'grudge attack at a drinking joint']},
    'Economic Crimes': {'hours': [9, 10, 11, 12, 13, 14, 15], 'weapon': 'none',
                        'mo': ['fake company received advance payment',
                               'cheque presented with a forged signature',
                               'public funds diverted through a ghost supplier',
                               'bribe solicited at an office counter',
                               'mobile money account taken over',
                               'title processed twice']},
    'Sex-related Offences': {'hours': [14, 15, 16, 17, 18, 20, 21, 22, 23, 0],
                             'weapon': 'none',
                             'mo': ['lured with money by a neighbour',
                                    'victim left in the care of a relative',
                                    'attacked on a lonely path',
                                    'followed from a drinking place',
                                    'threatened and forced into a house']},
    'Child-related Offences': {'hours': [8, 9, 10, 14, 15, 16, 17, 18], 'weapon': 'none',
                               'mo': ['child repeatedly beaten by a guardian',
                                      'minor denied food and medical care',
                                      'child found selling on the street at night',
                                      'child separated from parents at a market',
                                      'child picked up by strangers']},
    'Breakings': {'hours': [22, 23, 0, 1, 2, 3, 4], 'weapon': 'blunt',
                  'mo': ['forced door with an iron bar', 'roof entry through iron sheets',
                         'unlocked window used to enter', 'shop shutter cut open at night',
                         'office drawer broken into']},
    'Thefts': {'hours': [10, 11, 12, 13, 14, 15, 16, 21, 22, 23, 0],
               'weapon': 'none',
               'mo': ['property stolen from an unattended stall',
                      'items lifted from a parked vehicle',
                      'shop stock found missing at stock take',
                      'motorcycle ridden away without keys',
                      'phone snatched at a stage',
                      'livestock driven away at night']},
    'Robberies': {'hours': [17, 18, 19, 20, 21, 22, 23, 0], 'weapon': 'firearm',
                  'mo': ['armed men blocked the road', 'shop raided at gunpoint',
                         'passengers robbed at a checkpoint',
                         'mobile money agent robbed at closing time',
                         'bag grabbed from a boda passenger']},
    'Assaults': {'hours': [18, 19, 20, 21, 22, 23], 'weapon': 'blunt',
                 'mo': ['fight outside a bar', 'argument over a boda fare',
                        'victim struck with a bottle', 'acid thrown during a quarrel',
                        'assault during a land dispute']},
    'Other Crimes in General': {'hours': [8, 9, 10, 12, 16, 17, 18, 19, 20, 21, 22],
                                'weapon': 'none',
                                'mo': ['person left home and did not return',
                                       'household items destroyed after a dispute',
                                       'fire started at a shop at night',
                                       'threats made over a land boundary',
                                       'victims recruited with a false job offer',
                                       'prisoner escaped from lawful custody']},
    'Terrorism': {'hours': [5, 6, 7, 18, 19, 20, 21], 'weapon': 'explosive',
                  'mo': ['suspicious package left at a bus park',
                         'improvised device recovered',
                         'attack planned against a public gathering']},
    'Political/Media Offences': {'hours': [9, 10, 11, 12, 13, 14, 15, 16],
                                 'weapon': 'none',
                                 'mo': ['sectarian statements made at a rally',
                                        'inciting supporters to violence',
                                        'campaign material destroyed',
                                        'election tally altered']},
    'Narcotics/Drugs': {'hours': [18, 19, 20, 21, 22, 23, 0], 'weapon': 'none',
                        'mo': ['suspected cannabis found in a rented room',
                               'group smoking in a den',
                               'packages recovered during a stop and search',
                               'drugs concealed in luggage at a border point']},
    'Other Laws': {'hours': [8, 9, 10, 11, 12, 13, 14, 15], 'weapon': 'none',
                   'mo': ['suspect found without valid immigration papers',
                          'timber harvested from a protected forest',
                          'protected fish species found at a landing site',
                          'unlicensed firearm recovered',
                          'enguli distilled without a licence']},
}

DEFAULT_PROFILE = {'hours': [8, 12, 16, 20], 'weapon': 'none', 'mo': ['incident reported to the station']}

# Known names attached to repeat patterns in each offence family. This lets
# the offender model learn from genuine histories rather than noise.
SPECIALISTS = {
    'Breakings': ['Denis Okot', 'Brian Ssekandi'],
    'Robberies': ['Patrick Oryema', 'Ivan Odongo', 'Richard Wamala'],
    'Thefts': ['Fred Kaggwa', 'Stephen Onzima', 'James Lubega'],
    'Economic Crimes': ['Joseph Byaruhanga', 'Michael Otim'],
    'Assaults': ['Alex Tumusiime', 'Denis Okot'],
    'Sex-related Offences': ['Fred Kaggwa', 'Sarah Namutebi'],
    'Narcotics/Drugs': ['Richard Wamala', 'Ivan Odongo'],
    'Other Crimes in General': ['Fred Kaggwa', 'Sarah Namutebi', 'Alex Tumusiime'],
}

TIME_BANDS = {
    'night': (20, 5),
    'morning': (6, 11),
    'afternoon': (12, 16),
    'evening': (17, 19),
}


def time_band_for(hour):
    if hour >= 20 or hour <= 5:
        return 'night'
    if hour <= 11:
        return 'morning'
    if hour <= 16:
        return 'afternoon'
    return 'evening'

OFFICERS = [
    'IP Okello Richard', 'AIP Nakato Susan', 'SGT Mugisha Paul', 'CPL Atim Grace',
    'DIP Ssali Moses', 'SIP Zawedde Joan', 'ASP Tumwine Alex', 'IP Odeke Francis',
]

VILLAGES = ['Kisenyi', 'Bwaise', 'Mulago', 'Katwe', 'Nakawa', 'Ntinda', 'Muyenga',
            'Kabalagala', 'Bugolobi', 'Kololo', 'Rubaga', 'Nansana', 'Entebbe',
            'Masaka Town', 'Gulu Town', 'Lira Town', 'Mbale Town', 'Mbarara Town']

GPS_COORDS = {
    'Kampala': (0.3476, 32.5825), 'Wakiso': (0.4047, 32.4572),
    'Mukono': (0.3553, 32.7546), 'Luweero': (0.8492, 32.4353),
    'Nakaseke': (0.7833, 32.2667), 'Kayunga': (0.7025, 32.8833),
    'Buikwe': (0.3333, 33.0333), 'Lira': (2.2499, 32.8998),
    'Apac': (1.9833, 32.5333), 'Dokolo': (1.9167, 33.1667),
    'Amolatar': (1.6333, 32.8333), 'Mbarara': (-0.6072, 30.6545),
    'Isingiro': (-0.8333, 30.8333), 'Kiruhura': (-0.2000, 30.8333),
    'Ntungamo': (-0.8833, 30.2667), 'Hoima': (1.4333, 31.3500),
    'Masindi': (1.6833, 31.7167), 'Buliisa': (2.1167, 31.4167),
    'Kibaale': (0.7833, 31.0833), 'Gulu': (2.7746, 32.2990),
    'Amuru': (2.8333, 31.9167), 'Nwoya': (2.6333, 32.0000),
    'Omoro': (2.7000, 32.5000), 'Arua': (3.0333, 30.9167),
    'Zombo': (2.5167, 30.9000), 'Nebbi': (2.4833, 31.1000),
    'Pakwach': (2.4667, 31.1667), 'Jinja': (0.4244, 33.2042),
    'Mayuge': (0.4500, 33.4833), 'Buyende': (1.1500, 33.1667),
    'Iganga': (0.6167, 33.4667), 'Luuka': (0.7000, 33.3000),
    'Kaliro': (0.9000, 33.5000), 'Kamuli': (0.9500, 33.1167),
    'Bugweri': (0.6333, 33.5500), 'Mbale': (1.0796, 34.1752),
    'Sironko': (1.2333, 34.2500), 'Bududa': (1.0167, 34.3333),
    'Manafwa': (0.9500, 34.2833), 'Moroto': (2.5333, 34.6667),
    'Nakapiripirit': (1.4167, 34.3667), 'Kotido': (2.9833, 34.1333),
    'Amudat': (1.9500, 34.9500), 'Kitgum': (3.2833, 32.8833),
    'Agago': (2.8333, 33.3333), 'Pader': (2.7500, 33.1500),
    'Lamwo': (3.5333, 32.5333), 'Masaka': (-0.3333, 31.7333),
    'Kalangala': (-0.3167, 32.2500), 'Rakai': (-0.7167, 31.4000),
    'Lyantonde': (-0.4000, 31.1667), 'Bushenyi': (-0.5333, 30.1833),
    'Mitooma': (-0.6167, 30.0333), 'Rubirizi': (-0.2667, 30.1167),
    'Sheema': (-0.5500, 30.3833),
}

STATION_SUFFIXES = ['Central', 'Division A', 'Division B', 'North', 'South', 'East', 'West']


class Command(BaseCommand):
    help = (
        'Seed CDCAS with Uganda Police regions, districts, stations, offences '
        'and a country-wide multi-year case dataset for demonstration and model training.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--cases', type=int, default=20000,
            help='Number of synthetic crime cases (default: 20000).',
        )
        parser.add_argument(
            '--years', type=int, default=5,
            help='How many years of history to generate, ending at --end-date (default: 5).',
        )
        parser.add_argument(
            '--end-date', type=str, default='',
            help='Last date to generate (YYYY-MM-DD). Defaults to today.',
        )
        parser.add_argument(
            '--seed', type=int, default=42,
            help='Random seed, so a demonstration dataset can be reproduced.',
        )
        parser.add_argument(
            '--flush', action='store_true',
            help='Delete existing crime data before reseeding.',
        )

    def handle(self, *args, **options):
        # Imported lazily so the data definitions in this module stay available
        # to the generator without a circular import at startup.
        from . import _seed_uganda

        _seed_uganda.run(self, options)
