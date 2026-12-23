

import xml.etree.ElementTree as ET
import re
import unicodedata
from typing import Dict

# This functon was written by ChatGPT after pretty painful back and forth asking and me debugging the code...
def parse_xaml(file_name: str) -> Dict[str, str]:
    tree: ET.ElementTree = ET.parse(file_name)
    root: ET.Element = tree.getroot()

    # Create a dictionary to store key-value pairs
    result: Dict[str, str] = {}

    # Iterate through the XML tree
    for elem in root.iter():
        # Check if the element is a String element within a ResourceDictionary
        if elem.tag.endswith('}String'):
            # Extract Key and Value attributes
            element_key = elem.attrib.get("{http://schemas.microsoft.com/winfx/2006/xaml}Key")
            if element_key is not None:
                element_value = elem.text.strip() if elem.text is not None else ""
                result[element_key] = element_value

    return result

file_suffix_dict = {
    'en': '',
    'de': '.de-de',
    'es': '.es-es',
    'fr': '.fr-fr',
    'it': '.it-it',
    'nl': '.nl-nl',
    'pl': '.pl-pl',
}

__languages_dict: dict[str, dict[str, str]] = {}

def get_name_from_dict(param_name: str, language_dict: dict[str, str]) -> str:
    if name := language_dict.get(param_name):
        return name
    elif param_name == 'parameterDescriptionDeviceType':
        # This is currently known to be the only one missing parameter from the dictionary. Just use plain English and continue
        return 'Device Type'
    else:
        print (f'ERROR language_dict: missing {param_name}')
        return param_name
    
def to_camel_case(text):
    # Find all alphanumeric sequences, including non-ASCII characters
    words = re.findall(r'[^\W_]+', text, re.UNICODE)
    # Convert each word to CamelCase
    camel_case_words = []
    for word in words:
        if word.isalpha():
            camel_case_word = word[0].upper() + word[1:]
        else:
            camel_case_word = word
        camel_case_words.append(camel_case_word)
    # Join the words to form the CamelCase text
    return ''.join(camel_case_words)


def get_name(param_name: str, language: str):
    if not (language_dict := __languages_dict.get(language)):
        language_dict = parse_xaml(f'./BCSServiceTool/resources/languages/stringresources{file_suffix_dict[language]}.xaml')
        __languages_dict[language] = language_dict
    
    return to_camel_case(get_name_from_dict(param_name, language_dict))


# Letters that Unicode decomposition does not turn into ASCII
__ascii_map = str.maketrans({'ł': 'l', 'Ł': 'L', 'ß': 'ss'})
# German umlauts have a conventional two-letter spelling
__ascii_map_de = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue'})

def to_ascii(text: str, language: str) -> str:
    text = unicodedata.normalize('NFC', text)
    if language == 'de':
        text = text.translate(__ascii_map_de)
    text = unicodedata.normalize('NFKD', text.translate(__ascii_map))
    text = ''.join(char for char in text if not unicodedata.combining(char))
    assert text.isascii(), f'No ASCII spelling for {text}'
    return text

# ebusd (26.1) accepts only ASCII letters, digits and underscores in message names, and stops loading the file otherwise
def get_message_name(param_name: str, language: str) -> str:
    return to_ascii(get_name(param_name, language), language)
