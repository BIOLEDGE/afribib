from connectors.ajol import AjolConnector
from connectors.afro_ima import AfroImaConnector
from connectors.scienceafrique import ScienceAfriqueConnector
from connectors.crossref import CrossrefConnector

CONNECTORS = {
    "ajol": AjolConnector,
    "afro_ima": AfroImaConnector,
    "scienceafrique": ScienceAfriqueConnector,
    "crossref": CrossrefConnector,
}
