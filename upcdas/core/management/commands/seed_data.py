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

# One or two chargeable offences for each category. Cases point at these, so
# the case detail screen, search and linkage model see a realistic offence.
OFFENCES_BY_CATEGORY = {
    'Homicide': [('Murder', 'Penal Code S.188'), ('Manslaughter', 'Penal Code S.190')],
    'Murder': [('Murder', 'Penal Code S.188')],
    'Aggravated Robbery': [('Aggravated robbery', 'Penal Code S.286')],
    'Simple Robbery': [('Robbery', 'Penal Code S.285')],
    'Defilement': [('Defilement of a child', 'Penal Code S.129')],
    'Rape': [('Rape', 'Penal Code S.123')],
    'Domestic Violence': [('Domestic violence', 'Domestic Violence Act S.4')],
    'Burglary': [('Burglary', 'Penal Code S.295')],
    'Theft': [('Theft', 'Penal Code S.254'), ('Theft by servant', 'Penal Code S.265')],
    'Motor Vehicle Theft': [('Motor vehicle theft', 'Penal Code S.265')],
    'Human Trafficking': [('Trafficking in persons', 'Anti-Trafficking Act S.3')],
    'Corruption': [('Corruption', 'Anti-Corruption Act S.2')],
    'Cyber Crime': [('Unauthorised access', 'Computer Misuse Act S.12')],
    'Drug Abuse': [('Unlawful possession of narcotics', 'Narcotic Drugs Act S.4')],
    'Economic Crime': [('Obtaining money by false pretences', 'Penal Code S.305')],
    'Land Fraud': [('Land fraud', 'Land Act S.90')],
    'Terrorism': [('Terrorism', 'Anti-Terrorism Act S.7')],
    'Wildlife Crime': [('Wildlife offence', 'Wildlife Act S.45')],
    'Child Abuse': [('Child abuse', 'Children Act S.7')],
    'Missing Persons': [('Missing person report', 'Police Standing Order')],
    'Traffic Offence': [
        ('Speeding (exceeding posted speed limits)', 'TRSA S.40'),
        ('Careless or reckless driving', 'TRSA S.42'),
        ('Driving under the influence (DUI) of alcohol or drugs', 'TRSA S.44'),
        ('Using a mobile phone while driving', 'TRSA S.41'),
        ('Careless overtaking or failing to keep left', 'TRSA S.43'),
        ('Disobeying traffic lights, road signs or police directions', 'TRSA S.45'),
        ('Blocking zebra crossings, bicycle lanes or road junctions', 'TRSA S.46'),
        ('Littering or causing pollution from a vehicle', 'NEA S.55'),
        ('Driving without a valid driving permit', 'TRSA S.34'),
        ('Riding without a valid rider permit', 'TRSA S.35'),
        ('Not wearing a seatbelt', 'TRSA S.39'),
        ('Riding without a crash helmet or not fastened properly', 'TRSA S.38'),
        ('Carrying excess passengers', 'TRSA S.37'),
        ('Using an unlicensed or uninsured vehicle', 'TRSA S.28 / MVA S.4'),
        ('Driving a vehicle in a Dangerous Mechanical Condition (DMC)', 'TRSA S.30'),
        ('Dangerous loading or overloading cargo', 'TRSA S.31'),
        ('Tampering with or obscuring number plates', 'TRSA S.32'),
        ('Lacking mandatory safety equipment (triangles/reflectors)', 'TRSA S.33'),
        ('Violating commercial route charts', 'TRSA S.47'),
    ],
    'Arson': [('Arson', 'Penal Code S.327')],
    'Fraud': [('Fraud', 'Penal Code S.305')],
    'Assault': [('Assault', 'Penal Code S.228')],
    'Kidnapping': [('Kidnapping', 'Penal Code S.243')],
}

PROPERTY_CATEGORIES = {
    'Aggravated Robbery', 'Simple Robbery', 'Burglary', 'Theft',
    'Motor Vehicle Theft', 'Economic Crime', 'Land Fraud', 'Fraud',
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


CATEGORIES = [
    ('Homicide', 'HOM', 'critical'),
    ('Murder', 'MUR', 'critical'),
    ('Aggravated Robbery', 'AGRB', 'critical'),
    ('Simple Robbery', 'SRB', 'high'),
    ('Defilement', 'DEF', 'critical'),
    ('Rape', 'RAP', 'critical'),
    ('Domestic Violence', 'DV', 'high'),
    ('Burglary', 'BGL', 'high'),
    ('Theft', 'THF', 'medium'),
    ('Motor Vehicle Theft', 'MVT', 'high'),
    ('Human Trafficking', 'HT', 'critical'),
    ('Corruption', 'COR', 'high'),
    ('Cyber Crime', 'CYB', 'medium'),
    ('Drug Abuse', 'DRG', 'medium'),
    ('Economic Crime', 'ECO', 'high'),
    ('Land Fraud', 'LFR', 'medium'),
    ('Terrorism', 'TER', 'critical'),
    ('Wildlife Crime', 'WLD', 'high'),
    ('Child Abuse', 'CHD', 'critical'),
    ('Missing Persons', 'MSP', 'medium'),
    ('Traffic Offence', 'TRF', 'low'),
    ('Arson', 'ARS', 'high'),
    ('Fraud', 'FRD', 'medium'),
    ('Assault', 'AST', 'medium'),
    ('Kidnapping', 'KDN', 'critical'),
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
    'Homicide': {'hours': [20, 21, 22, 23, 0, 1, 2], 'weapon': 'blade',
                 'mo': ['body found in a drainage channel', 'assault during a bar dispute',
                        'attacked while walking home alone']},
    'Murder': {'hours': [19, 20, 21, 22, 23, 0, 1], 'weapon': 'blade',
               'mo': ['repeated blows to the head', 'body dumped near the swamp',
                      'grudge attack at a drinking joint']},
    'Aggravated Robbery': {'hours': [19, 20, 21, 22, 23, 0, 1], 'weapon': 'firearm',
                           'mo': ['armed men blocked the road', 'shop raided at gunpoint',
                                  'passengers robbed at a checkpoint']},
    'Simple Robbery': {'hours': [17, 18, 19, 20, 21, 22], 'weapon': 'blade',
                       'mo': ['phone snatched at a stage', 'bag grabbed from a boda passenger',
                              'threatened with a knife along the footpath']},
    'Defilement': {'hours': [14, 15, 16, 17, 18], 'weapon': 'none',
                   'mo': ['lured with money by a neighbour', 'victim left in the care of a relative',
                          'assault at a relatives home']},
    'Rape': {'hours': [20, 21, 22, 23, 0, 1], 'weapon': 'none',
             'mo': ['attacked on a lonely path', 'followed from a drinking place',
                    'threatened and forced into a house']},
    'Domestic Violence': {'hours': [18, 19, 20, 21, 22], 'weapon': 'blunt',
                          'mo': ['quarrel over household money', 'assault during a domestic argument',
                                 'repeated threats within the home']},
    'Burglary': {'hours': [22, 23, 0, 1, 2, 3, 4], 'weapon': 'blunt',
                 'mo': ['forced door with an iron bar', 'roof entry through iron sheets',
                        'unlocked window used to enter']},
    'Theft': {'hours': [10, 11, 12, 13, 14, 15, 16], 'weapon': 'none',
              'mo': ['property stolen from an unattended stall', 'items lifted from a parked vehicle',
                     'shop stock found missing at stock take']},
    'Motor Vehicle Theft': {'hours': [21, 22, 23, 0, 1, 2, 3], 'weapon': 'none',
                            'mo': ['vehicle taken from a parking yard', 'motorcycle ridden away without keys',
                                   'vehicle broken into and driven off']},
    'Human Trafficking': {'hours': [8, 9, 10, 11, 12, 13, 14], 'weapon': 'none',
                          'mo': ['victims recruited with a false job offer', 'group moved through a border point',
                                 'young people held at a lodge']},
    'Corruption': {'hours': [9, 10, 11, 12, 13, 14, 15], 'weapon': 'none',
                   'mo': ['bribe solicited at an office counter', 'public funds diverted through a ghost supplier',
                          'payment demanded to release documents']},
    'Cyber Crime': {'hours': [9, 10, 11, 12, 13, 14, 20, 21, 22], 'weapon': 'none',
                    'mo': ['mobile money account taken over', 'fake link used to capture a PIN',
                           'social media account used to demand money']},
    'Drug Abuse': {'hours': [18, 19, 20, 21, 22, 23, 0], 'weapon': 'none',
                   'mo': ['suspected cannabis found in a rented room', 'group smoking in a den',
                          'packages recovered during a stop and search']},
    'Economic Crime': {'hours': [9, 10, 11, 12, 13, 14, 15], 'weapon': 'none',
                       'mo': ['fake company received advance payment', 'cheque presented with forged signature',
                              'investors paid into a briefcase company']},
    'Land Fraud': {'hours': [9, 10, 11, 12, 13, 14, 15], 'weapon': 'none',
                   'mo': ['title processed twice', 'boundary moved while owners were away',
                          'fake sale agreement presented']},
    'Terrorism': {'hours': [5, 6, 7, 18, 19, 20, 21], 'weapon': 'explosive',
                  'mo': ['suspicious package left at a bus park', 'improvised device recovered',
                         'attack planned against a public gathering']},
    'Wildlife Crime': {'hours': [5, 6, 7, 18, 19, 20, 21], 'weapon': 'firearm',
                       'mo': ['ivory hidden in a timber consignment', 'game meat transported at night',
                              'wire snares recovered in the park']},
    'Child Abuse': {'hours': [14, 15, 16, 17, 18], 'weapon': 'none',
                    'mo': ['child repeatedly beaten by a guardian', 'minor denied food and medical care',
                           'child found selling on the street at night']},
    'Missing Persons': {'hours': [8, 9, 10, 16, 17, 18, 19], 'weapon': 'none',
                        'mo': ['person left home and did not return', 'child separated from parents at a market',
                               'traveller last seen at a bus terminal']},
    'Traffic Offence': {'hours': [6, 7, 8, 9, 12, 16, 17, 18, 19, 20, 21], 'weapon': 'none',
                        'mo': ['motorcycle knocked a pedestrian at a crossing',
                               'vehicle overtook on a blind corner and caused a collision',
                               'driver found without a valid driving permit',
                               'driver tested above the legal alcohol limit at a checkpoint',
                               'rider was not wearing a crash helmet',
                               'vehicle was overloaded with passengers and luggage',
                               'number plate had been obscured to avoid cameras',
                               'driver ran a red light at a busy junction',
                               'vehicle was in a dangerous mechanical condition',
                               'commercial vehicle used a route outside its chart']},
    'Arson': {'hours': [21, 22, 23, 0, 1, 2, 3], 'weapon': 'explosive',
              'mo': ['fire started at a shop at night', 'house set alight after a dispute',
                     'petrol poured on a kiosk']},
    'Fraud': {'hours': [9, 10, 11, 12, 13, 14, 15], 'weapon': 'none',
              'mo': ['goods supplied on a false promise', 'mobile money agent short-changed through a con',
                     'fake receipt used to collect payment']},
    'Assault': {'hours': [18, 19, 20, 21, 22, 23], 'weapon': 'blunt',
                'mo': ['fight outside a bar', 'argument over a boda fare',
                       'victim struck with a bottle']},
    'Kidnapping': {'hours': [18, 19, 20, 21, 22, 23, 0], 'weapon': 'firearm',
                   'mo': ['victim bundled into a vehicle', 'ransom demand made by phone',
                          'child picked up by strangers']},
}

DEFAULT_PROFILE = {'hours': [8, 12, 16, 20], 'weapon': 'none', 'mo': ['incident reported to the station']}

# Known names attached to repeat patterns in each offence family. This lets
# the offender model learn from genuine histories rather than noise.
SPECIALISTS = {
    'Burglary': ['Denis Okot', 'Brian Ssekandi'],
    'Aggravated Robbery': ['Patrick Oryema', 'Ivan Odongo'],
    'Simple Robbery': ['Richard Wamala', 'Alex Tumusiime'],
    'Theft': ['Fred Kaggwa', 'Stephen Onzima'],
    'Motor Vehicle Theft': ['James Lubega', 'Ivan Odongo'],
    'Fraud': ['Joseph Byaruhanga', 'Michael Otim'],
    'Cyber Crime': ['Michael Otim', 'Brian Ssekandi'],
    'Assault': ['Alex Tumusiime', 'Denis Okot'],
    'Domestic Violence': ['Fred Kaggwa', 'Sarah Namutebi'],
    'Drug Abuse': ['Richard Wamala', 'Ivan Odongo'],
    'Land Fraud': ['Joseph Byaruhanga', 'Fred Kaggwa'],
    'Arson': ['Denis Okot', 'Alex Tumusiime'],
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
