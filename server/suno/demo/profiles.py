"""Los tres perfiles de la demo: vial (por abscisas), edificación (por pisos) y urbanismo (por
manzanas).

**Todo es ficticio**: obras, empresas, personas, NIT y documentos (prefijo `9999…`, que no se
asigna), correos en `@demo.suno.invalid` y dominios `.invalid`. Las coordenadas caen en zonas
plausibles (sin direcciones de nadie). Las cifras son verosímiles para Colombia, no reales.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from suno.management.commands.seed_control_demo import (
    DOC,
    ContractSpec,
    ControlProfile,
    Cost,
    K,
    Leaf,
    S,
)
from suno.management.commands.seed_correspondence_demo import DirectorySpec, EntitySpec

__all__ = ["PROFILES", "EquipmentSpec", "PortfolioProfile"]

Chapters = list[tuple[str, str, list[tuple[str, str, str, str, str]]]]

#: Las diez hojas, por posición (ver `ControlProfile`): (etapa, frente, inicio, duración,
#: [(código, parte de la cantidad del presupuesto)], rendimiento, con línea base, % validado).
_SKELETON: list[tuple[int, int, int, int, tuple[tuple[str, str], ...], str, bool, str | None]] = [
    (0, 0, 0, 20, (("1.1", "1"),), "1", True, None),
    (0, 0, 14, 28, (("1.2", "1"),), "0.95", True, None),
    (0, 0, 0, 30, (), "1", True, "60"),
    (1, 0, 35, 50, (("2.1", "0.55"),), "0.90", True, None),
    (1, 1, 49, 50, (("2.1", "0.45"),), "1.10", True, None),
    (1, 2, 84, 60, (("2.2", "1"),), "0.75", True, None),
    (2, 0, 98, 45, (("3.1", "0.55"), ("3.2", "0.5")), "0.85", True, None),
    (2, 1, 126, 45, (("3.1", "0.45"), ("3.2", "0.5")), "0.70", True, None),
    (3, 2, 154, 60, (("4.1", "1"),), "0.80", True, None),
    (3, 1, 196, 60, (("4.2", "1"),), "1", False, None),
]


def _leaves(names: list[str], fronts: list[str], chapters: Chapters) -> list[Leaf]:
    quantity = {code: Decimal(q) for _, _, rows in chapters for code, _, _, q, _ in rows}
    built = []
    for name, (stage, front, offset, days, plan, perf, baseline, pct) in zip(
        names, _SKELETON, strict=True
    ):
        planned = tuple(
            (code, str((quantity[code] * Decimal(part)).quantize(Decimal("0.0001"))))
            for code, part in plan
        )
        built.append(
            Leaf(stage, name, fronts[front], offset, days, planned, Decimal(perf), baseline, pct)
        )
    return built


@dataclass(frozen=True)
class EquipmentSpec:
    type_code: str
    type_name: str
    code: str
    name: str
    ownership: str
    maker: str
    model: str
    year: int
    #: Tarifa por hora: (propiedad, operación, mantenimiento, operador).
    rate: tuple[int, int, int, int]
    activity: str
    item: str
    #: Partes de la lista de chequeo preoperacional; la primera es crítica.
    checklist: tuple[str, ...] = ("Frenos y dirección", "Niveles de aceite", "Luces y pito")


@dataclass(frozen=True)
class PortfolioProfile:
    key: str
    name: str
    description: str
    control: ControlProfile
    directory: DirectorySpec
    #: Color de las fotos generadas (RGB).
    color: tuple[int, int, int]
    #: Centro de la obra (lat, lon) y el trazado o los lotes de la capa, en [lon, lat].
    center: tuple[float, float]
    layer_name: str
    layer: list[dict[str, object]]
    equipment: list[EquipmentSpec]
    #: (código, nombre, tipo, desplazamiento en lat, en lon) de los lugares de inventario.
    sites: list[tuple[str, str, str, float, float]]
    #: Qué se inspecciona en campo (formulario de calidad).
    inspections: list[str] = field(default_factory=list)


def _cost(
    offset: int,
    kind: object,
    scope: object,
    codes: tuple[str, ...],
    chapter: str,
    amount: str,
    description: str,
    third: str,
    doc: object,
    task: str = "",
) -> Cost:
    return Cost(offset, kind, scope, codes, chapter, amount, description, third, doc, task)


# --------------------------------------------------------------------------------------------
# Vial: Mejoramiento vía Tunja–Villa de Leyva, tramo 2 (por abscisas).
# --------------------------------------------------------------------------------------------
_VIAL_CHAPTERS: Chapters = [
    ("1", "Preliminares", [
        ("1.1", "Localización y replanteo del corredor", "km", "7.2", "4800000"),
        ("1.2", "Desmonte y limpieza", "ha", "5.4", "9500000"),
    ]),
    ("2", "Movimiento de tierras", [
        ("2.1", "Excavación sin clasificar", "m3", "38000", "21000"),
        ("2.2", "Terraplén compactado", "m3", "22000", "32000"),
    ]),
    ("3", "Pavimento", [
        ("3.1", "Base granular clase A", "m3", "9000", "145000"),
        ("3.2", "Mezcla asfáltica MDC-19", "m3", "2600", "890000"),
    ]),
    ("4", "Drenaje y señalización", [
        ("4.1", "Alcantarilla en tubería de 36 pulgadas", "ml", "420", "1250000"),
        ("4.2", "Señal vertical de reglamentación", "un", "64", "680000"),
    ]),
]  # fmt: skip
_VIAL_FRONTS = ["K0+000 – K2+500", "K2+500 – K5+000", "K5+000 – K7+200"]
_VIAL_NAMES = [
    "Replanteo del eje", "Desmonte y limpieza", "Permisos ambientales y de ocupación",
    "Cortes K0–K2", "Cortes K2–K5", "Terraplenes K5–K7", "Base granular K0–K3",
    "Base granular y carpeta K3–K7", "Alcantarillas", "Señalización vertical",
]  # fmt: skip

VIAL = PortfolioProfile(
    key="vial",
    name="Mejoramiento vía Tunja–Villa de Leyva, tramo 2 (demo)",
    description="Obra lineal de 7,2 km por abscisas. Datos ficticios de demostración.",
    control=ControlProfile(
        project_code="VIA",
        budget_name="Presupuesto contractual vial (demo)",
        level="Abscisa",
        chapters=_VIAL_CHAPTERS,
        stages=["Preliminares", "Movimiento de tierras", "Pavimento", "Drenaje y señalización"],
        leaves=_leaves(_VIAL_NAMES, _VIAL_FRONTS, _VIAL_CHAPTERS),
        costs=[
            _cost(
                10,
                K.MATERIALS,
                S.ITEM,
                ("1.1",),
                "",
                "9800000",
                "Mojones y pintura de replanteo",
                "Topografía Altiplano SAS (demo)",
                DOC.INVOICE,
                _VIAL_NAMES[0],
            ),
            _cost(
                70,
                K.RENTED_EQUIPMENT,
                S.ITEM,
                ("2.1",),
                "",
                "64000000",
                "Bulldozer D6 alquilado",
                "Alquiladora Boyacá (demo)",
                DOC.INVOICE,
                _VIAL_NAMES[4],
            ),
            _cost(
                105,
                K.MATERIALS,
                S.ITEM,
                ("3.1",),
                "",
                "420000000",
                "Base granular clase A",
                "Agregados La Sabana (demo)",
                DOC.INVOICE,
                _VIAL_NAMES[6],
            ),
            _cost(
                115,
                K.MATERIALS,
                S.ITEM,
                ("3.2",),
                "",
                "610000000",
                "Mezcla asfáltica MDC-19",
                "Asfaltos del Centro (demo)",
                DOC.INVOICE,
                _VIAL_NAMES[6],
            ),
            _cost(
                130,
                K.LABOR,
                S.SELECTION,
                ("3.1", "3.2"),
                "3",
                "38000000",
                "Cuadrilla de pavimentos (quincenas)",
                "Cuadrilla Moreno (demo)",
                DOC.COLLECTION_ACCOUNT,
            ),
            _cost(
                160,
                K.MATERIALS,
                S.ITEM,
                ("4.1",),
                "",
                "196000000",
                "Tubería de 36 pulgadas",
                "Tubos y Drenajes (demo)",
                DOC.INVOICE,
                _VIAL_NAMES[8],
            ),
            _cost(
                165,
                K.OTHER,
                S.CHAPTER,
                (),
                "1",
                "14500000",
                "Pólizas y permisos ambientales",
                "Aseguradora Demo",
                DOC.RECEIPT,
            ),
        ],  # fmt: skip
        payroll=_cost(
            0,
            K.PAYROLL,
            S.INDIRECT,
            (),
            "",
            "24500000",
            "Nómina de dirección de obra",
            "Nómina interna",
            DOC.PAYROLL,
        ),  # fmt: skip
        duplicate=_cost(
            90,
            K.MATERIALS,
            S.ITEM,
            ("2.2",),
            "",
            "18400000",
            "Material de terraplén (factura duplicada)",
            "Agregados La Sabana (demo)",
            DOC.INVOICE,
        ),  # fmt: skip
        draft=_cost(
            0,
            K.MATERIALS,
            S.ITEM,
            ("4.1",),
            "",
            "7600000",
            "Cabezotes de alcantarilla",
            "Tubos y Drenajes (demo)",
            DOC.INVOICE,
            _VIAL_NAMES[8],
        ),  # fmt: skip
        rejected=_cost(
            0,
            K.OTHER,
            S.INDIRECT,
            (),
            "",
            "1250000",
            "Viáticos del recorrido de la interventoría",
            "",
            DOC.RECEIPT,
        ),  # fmt: skip
        materials=[
            ("CEM-01", "Cemento gris 50 kg", "und", "Cementos"),
            ("BAS-01", "Base granular clase A", "m3", "Agregados"),
            ("GEO-01", "Geotextil no tejido", "m2", "Geosintéticos"),
            ("EMU-01", "Emulsión asfáltica CRR-1", "gal", "Asfaltos"),
        ],
        supplier=("Ferretería Vial del Norte (demo)", "999000101"),
        warehouses=("Almacén K0+000", "Acopio K5+000"),
        workers=(
            ("9999000101", "Héctor Bermúdez (demo)", "Oficial", "92000.00"),
            ("9999000102", "Rosa Peñuela (demo)", "Ayudante", "68000.00"),
            ("9999000103", "Wilson Cárdenas (demo)", "Oficial", "92000.00"),
            ("9999000104", "Luz Dary Gil (demo)", "Ayudante", "68000.00"),
            ("9999000105", "Fredy Ávila (demo)", "Ayudante", "68000.00"),
        ),
        timesheet_weeks=3,
        equipment=(
            "RET-VIA",
            "Retroexcavadora de llantas",
            "VIA-RET-01",
            "Retroexcavadora CAT 420 (demo)",
            "Cortes y cunetas",
        ),  # fmt: skip
        trip=(
            "Material de cantera (demo)",
            "Cantera El Roble (demo)",
            "Vía Tunja–Villa de Leyva",
            "Volquetas del Altiplano (demo)",
            "DEM101",
        ),  # fmt: skip
        earthworks=ContractSpec(
            "Movimiento de tierras del corredor",
            "Movimientos Andinos SAS (demo)",
            ("19500", "29800"),
        ),
        amendment="Mayor volumen de corte en el K3+200 por inestabilidad del talud",
        piecework=ContractSpec(
            "Riego y compactación de carpeta (destajo)", "Cuadrilla Moreno (demo)", ("95000",)
        ),
        networks=ContractSpec(
            "Construcción de alcantarillas", "Drenajes Viales SAS (demo)", ("1090000",)
        ),
        pending=ContractSpec(
            "Suministro e instalación de señales", "Señales y Demarcación (demo)", ("640000",)
        ),
    ),
    directory=DirectorySpec(
        supervisor=EntitySpec("Interventoría Corredor Boyacá (demo)", "interventoria-vial.invalid"),
        client=EntitySpec("Instituto Departamental de Vías (demo)", "vias-depto.invalid"),
        supplier=EntitySpec("Asfaltos del Centro (demo)", "asfaltos-centro.invalid"),
        contact=(
            "Paula Restrepo (demo)",
            "Directora de interventoría",
            "paula.restrepo@interventoria-vial.invalid",
        ),
    ),
    color=(196, 120, 52),
    center=(5.585, -73.445),
    layer_name="Trazado vía tramo 2 (demo)",
    layer=[
        {
            "type": "Feature",
            "properties": {"nombre": "Eje K0+000 – K7+200"},
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [-73.4120, 5.5560],
                    [-73.4230, 5.5650],
                    [-73.4360, 5.5760],
                    [-73.4480, 5.5850],
                    [-73.4610, 5.5960],
                    [-73.4720, 5.6070],
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"nombre": "Fuente de material El Roble"},
            "geometry": {"type": "Point", "coordinates": [-73.4300, 5.5600]},
        },
    ],  # fmt: skip
    equipment=[
        EquipmentSpec(
            "MOT",
            "Motoniveladora",
            "VIA-MOT-01",
            "Motoniveladora 140K (demo)",
            "own",
            "Caterpillar",
            "140K",
            2018,
            (95000, 130000, 48000, 40000),
            "Perfilado de base",
            "3.1",
        ),
        EquipmentSpec(
            "VIB",
            "Vibrocompactador",
            "VIA-VIB-01",
            "Vibrocompactador CS533 (demo)",
            "own",
            "Caterpillar",
            "CS533",
            2020,
            (70000, 90000, 35000, 36000),
            "Compactación de terraplén",
            "2.2",
        ),
        EquipmentSpec(
            "VOL",
            "Volqueta",
            "VIA-VOL-01",
            "Volqueta doble troque (demo)",
            "rented",
            "Kenworth",
            "T800",
            2017,
            (60000, 85000, 30000, 32000),
            "Acarreo de material",
            "2.1",
        ),
    ],  # fmt: skip
    sites=[
        ("VIA-BOD", "Bodega campamento K0+000", "warehouse", -0.028, 0.032),
        ("VIA-ACO1", "Acopio de agregados K3+000", "stockpile", 0.000, 0.000),
        ("VIA-ACO2", "Acopio de tubería K6+500", "stockpile", 0.018, -0.024),
        ("VIA-FR1", "Frente K2+500 – K5+000", "work_front", -0.006, 0.006),
    ],
    inspections=[
        "Densidad de terraplén",
        "Espesor de base",
        "Temperatura de mezcla",
        "Alineamiento de alcantarilla",
    ],  # fmt: skip
)

# --------------------------------------------------------------------------------------------
# Edificación: Torre residencial Alameda, 12 pisos (por pisos).
# --------------------------------------------------------------------------------------------
_EDIF_CHAPTERS: Chapters = [
    ("1", "Cimentación", [
        ("1.1", "Pilotes preexcavados de 60 cm", "ml", "1800", "420000"),
        ("1.2", "Dados y vigas de cimentación", "m3", "320", "980000"),
    ]),
    ("2", "Estructura", [
        ("2.1", "Concreto de columnas y placas", "m3", "2400", "1150000"),
        ("2.2", "Acero de refuerzo", "kg", "260000", "5600"),
    ]),
    ("3", "Mampostería y pañetes", [
        ("3.1", "Muro en bloque de arcilla", "m2", "9800", "68000"),
        ("3.2", "Pañete liso en muros", "m2", "19000", "24000"),
    ]),
    ("4", "Instalaciones y acabados", [
        ("4.1", "Red hidrosanitaria por apartamento", "un", "96", "6800000"),
        ("4.2", "Enchape de pisos", "m2", "7200", "92000"),
    ]),
]  # fmt: skip
_EDIF_FRONTS = ["Sótano y piso 1", "Pisos 2 a 6", "Pisos 7 a 12"]
_EDIF_NAMES = [
    "Pilotaje", "Dados y vigas de amarre", "Licencias y permisos de vecindad",
    "Estructura pisos 1 a 6", "Estructura pisos 7 a 12", "Cubierta y tanques",
    "Mampostería pisos 2 a 6", "Mampostería pisos 7 a 12", "Redes hidrosanitarias",
    "Enchapes",
]  # fmt: skip

EDIFICACION = PortfolioProfile(
    key="edificacion",
    name="Torre residencial Alameda, 12 pisos (demo)",
    description="Edificio de 96 apartamentos, por pisos. Datos ficticios de demostración.",
    control=ControlProfile(
        project_code="EDI",
        budget_name="Presupuesto contractual torre (demo)",
        level="Piso",
        chapters=_EDIF_CHAPTERS,
        stages=["Cimentación", "Estructura", "Mampostería y pañetes", "Instalaciones y acabados"],
        leaves=_leaves(_EDIF_NAMES, _EDIF_FRONTS, _EDIF_CHAPTERS),
        costs=[
            _cost(
                10,
                K.MATERIALS,
                S.ITEM,
                ("1.1",),
                "",
                "180000000",
                "Concreto para pilotes",
                "Concretos Santander (demo)",
                DOC.INVOICE,
                _EDIF_NAMES[0],
            ),
            _cost(
                70,
                K.RENTED_EQUIPMENT,
                S.ITEM,
                ("2.1",),
                "",
                "46000000",
                "Torre grúa (alquiler mensual)",
                "Grúas del Oriente (demo)",
                DOC.INVOICE,
                _EDIF_NAMES[4],
            ),
            _cost(
                105,
                K.MATERIALS,
                S.ITEM,
                ("3.1",),
                "",
                "240000000",
                "Bloque de arcilla N.º 5",
                "Ladrillera La Meseta (demo)",
                DOC.INVOICE,
                _EDIF_NAMES[6],
            ),
            _cost(
                110,
                K.MATERIALS,
                S.ITEM,
                ("3.2",),
                "",
                "96000000",
                "Mortero premezclado",
                "Concretos Santander (demo)",
                DOC.INVOICE,
                _EDIF_NAMES[6],
            ),
            _cost(
                130,
                K.LABOR,
                S.SELECTION,
                ("3.1", "3.2"),
                "3",
                "52000000",
                "Cuadrilla de mampostería (quincenas)",
                "Cuadrilla Lizarazo (demo)",
                DOC.COLLECTION_ACCOUNT,
            ),
            _cost(
                160,
                K.MATERIALS,
                S.ITEM,
                ("4.1",),
                "",
                "210000000",
                "Tubería y accesorios hidrosanitarios",
                "Hidráulicos del Valle (demo)",
                DOC.INVOICE,
                _EDIF_NAMES[8],
            ),
            _cost(
                165,
                K.OTHER,
                S.CHAPTER,
                (),
                "1",
                "22000000",
                "Pólizas y licencia de construcción",
                "Aseguradora Demo",
                DOC.RECEIPT,
            ),
        ],  # fmt: skip
        payroll=_cost(
            0,
            K.PAYROLL,
            S.INDIRECT,
            (),
            "",
            "31000000",
            "Nómina de dirección de obra",
            "Nómina interna",
            DOC.PAYROLL,
        ),  # fmt: skip
        duplicate=_cost(
            90,
            K.MATERIALS,
            S.ITEM,
            ("2.2",),
            "",
            "26500000",
            "Acero de refuerzo (factura duplicada)",
            "Aceros del Oriente (demo)",
            DOC.INVOICE,
        ),  # fmt: skip
        draft=_cost(
            0,
            K.MATERIALS,
            S.ITEM,
            ("4.1",),
            "",
            "8900000",
            "Llaves y registros",
            "Hidráulicos del Valle (demo)",
            DOC.INVOICE,
            _EDIF_NAMES[8],
        ),  # fmt: skip
        rejected=_cost(
            0,
            K.OTHER,
            S.INDIRECT,
            (),
            "",
            "640000",
            "Refrigerios del comité de obra",
            "",
            DOC.RECEIPT,
        ),  # fmt: skip
        materials=[
            ("CEM-01", "Cemento gris 50 kg", "und", "Cementos"),
            ("ARE-01", "Arena de pega", "m3", "Agregados"),
            ("ACE-12", "Varilla de 1/2 pulgada", "kg", "Aceros"),
            ("BLO-05", "Bloque de arcilla N.º 5", "und", "Mampostería"),
        ],
        supplier=("Depósito La Alameda (demo)", "999000202"),
        warehouses=("Almacén sótano", "Acopio piso 7"),
        workers=(
            ("9999000201", "Óscar Villamizar (demo)", "Oficial", "95000.00"),
            ("9999000202", "Nidia Carreño (demo)", "Ayudante", "70000.00"),
            ("9999000203", "Jairo Mantilla (demo)", "Oficial", "95000.00"),
            ("9999000204", "Edwin Pabón (demo)", "Ayudante", "70000.00"),
            ("9999000205", "Yaneth Rueda (demo)", "Ayudante", "70000.00"),
            ("9999000206", "Germán Ortiz (demo)", "Oficial", "95000.00"),
            ("9999000207", "Carlos Duarte (demo)", "Ayudante", "70000.00"),
            ("9999000208", "Milena Sandoval (demo)", "Ayudante", "70000.00"),
        ),
        timesheet_weeks=3,
        equipment=(
            "MEZ",
            "Mezcladora de concreto",
            "EDI-MEZ-01",
            "Mezcladora de concreto 1 saco (demo)",
            "Concreto de placas",
        ),  # fmt: skip
        trip=(
            "Escombros (demo)",
            "Torre Alameda",
            "Escombrera municipal (demo)",
            "Transportes Oriente (demo)",
            "DEM202",
        ),  # fmt: skip
        earthworks=ContractSpec(
            "Estructura en concreto de la torre",
            "Estructuras Santander SAS (demo)",
            ("1060000", "5100"),
        ),
        amendment="Mayor volumen de concreto por cambio en las placas de los pisos 7 a 12",
        piecework=ContractSpec("Pega de bloque (destajo)", "Cuadrilla Lizarazo (demo)", ("21000",)),
        networks=ContractSpec(
            "Redes hidrosanitarias", "Hidráulicos del Valle (demo)", ("6300000",)
        ),
        pending=ContractSpec(
            "Suministro e instalación de enchapes", "Acabados Finos (demo)", ("86000",)
        ),
    ),
    directory=DirectorySpec(
        supervisor=EntitySpec("Supervisión Técnica Alameda (demo)", "supervision-alameda.invalid"),
        client=EntitySpec("Fiduciaria Proyecto Alameda (demo)", "fiducia-alameda.invalid"),
        supplier=EntitySpec("Concretos Santander (demo)", "concretos-santander.invalid"),
        contact=(
            "Diana Celis (demo)",
            "Supervisora técnica",
            "diana.celis@supervision-alameda.invalid",
        ),
    ),
    color=(64, 112, 176),
    center=(7.118, -73.112),
    layer_name="Lote torre Alameda (demo)",
    layer=[
        {
            "type": "Feature",
            "properties": {"nombre": "Lote"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-73.1126, 7.1176],
                        [-73.1114, 7.1176],
                        [-73.1114, 7.1186],
                        [-73.1126, 7.1186],
                        [-73.1126, 7.1176],
                    ]
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"nombre": "Huella de la torre"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-73.1123, 7.1178],
                        [-73.1117, 7.1178],
                        [-73.1117, 7.1183],
                        [-73.1123, 7.1183],
                        [-73.1123, 7.1178],
                    ]
                ],
            },
        },
    ],  # fmt: skip
    equipment=[
        EquipmentSpec(
            "GRU",
            "Torre grúa",
            "EDI-GRU-01",
            "Torre grúa 50 m (demo)",
            "rented",
            "Potain",
            "MC 125",
            2016,
            (120000, 90000, 40000, 45000),
            "Izaje de acero y formaleta",
            "2.1",
        ),
        EquipmentSpec(
            "MON",
            "Montacargas",
            "EDI-MON-01",
            "Montacargas de obra (demo)",
            "own",
            "Alimak",
            "Scando 650",
            2019,
            (40000, 30000, 15000, 30000),
            "Subida de bloque",
            "3.1",
        ),
        EquipmentSpec(
            "BOM",
            "Bomba de concreto",
            "EDI-BOM-01",
            "Bomba estacionaria (demo)",
            "own",
            "Putzmeister",
            "BSA 1409",
            2021,
            (80000, 95000, 38000, 36000),
            "Bombeo de placas",
            "2.1",
        ),
    ],  # fmt: skip
    sites=[
        ("EDI-BOD", "Almacén sótano 1", "warehouse", 0.0, 0.0),
        ("EDI-ACO1", "Acopio de bloque, piso 1", "stockpile", 0.0003, 0.0004),
        ("EDI-ACO2", "Acopio de acero, patio", "stockpile", -0.0003, -0.0004),
        ("EDI-FR1", "Frente pisos 7 a 12", "work_front", 0.0002, -0.0002),
    ],
    inspections=[
        "Plomo de columnas",
        "Vaciado de placa",
        "Prueba hidrostática",
        "Alineamiento de muros",
    ],  # fmt: skip
)

# --------------------------------------------------------------------------------------------
# Urbanismo: Urbanización Los Cerezos, etapa 1 (por manzanas).
# --------------------------------------------------------------------------------------------
_URB_CHAPTERS: Chapters = [
    ("1", "Redes de acueducto", [
        ("1.1", "Tubería PVC de 4 pulgadas", "ml", "3200", "98000"),
        ("1.2", "Acometidas domiciliarias", "un", "180", "620000"),
    ]),
    ("2", "Alcantarillado", [
        ("2.1", "Tubería de alcantarillado de 10 pulgadas", "ml", "2900", "165000"),
        ("2.2", "Pozos de inspección", "un", "42", "3800000"),
    ]),
    ("3", "Vías internas", [
        ("3.1", "Subbase granular", "m3", "4200", "118000"),
        ("3.2", "Pavimento rígido de 18 cm", "m2", "11500", "165000"),
    ]),
    ("4", "Andenes, zonas verdes y alumbrado", [
        ("4.1", "Andén en concreto", "m2", "5200", "92000"),
        ("4.2", "Luminaria LED en poste", "un", "75", "3400000"),
    ]),
]  # fmt: skip
_URB_FRONTS = ["Manzana A", "Manzana B", "Manzana C"]
_URB_NAMES = [
    "Red de acueducto", "Acometidas", "Permisos de vertimiento", "Colector manzanas A y B",
    "Colector manzana C", "Pozos de inspección", "Vía interna 1", "Vía interna 2", "Andenes",
    "Alumbrado público",
]  # fmt: skip

URBANISMO = PortfolioProfile(
    key="urbanismo",
    name="Urbanización Los Cerezos, etapa 1 (demo)",
    description="Urbanismo de 180 lotes en tres manzanas. Datos ficticios de demostración.",
    control=ControlProfile(
        project_code="URB",
        budget_name="Presupuesto contractual urbanismo (demo)",
        level="Manzana",
        chapters=_URB_CHAPTERS,
        stages=[
            "Redes de acueducto",
            "Alcantarillado",
            "Vías internas",
            "Andenes, zonas verdes y alumbrado",
        ],  # fmt: skip
        leaves=_leaves(_URB_NAMES, _URB_FRONTS, _URB_CHAPTERS),
        costs=[
            _cost(
                10,
                K.MATERIALS,
                S.ITEM,
                ("1.1",),
                "",
                "142000000",
                "Tubería PVC de 4 pulgadas",
                "Tuberías de Antioquia (demo)",
                DOC.INVOICE,
                _URB_NAMES[0],
            ),
            _cost(
                70,
                K.RENTED_EQUIPMENT,
                S.ITEM,
                ("2.1",),
                "",
                "28000000",
                "Retroexcavadora de oruga alquilada",
                "Alquiler Oriente Antioqueño (demo)",
                DOC.INVOICE,
                _URB_NAMES[4],
            ),
            _cost(
                105,
                K.MATERIALS,
                S.ITEM,
                ("3.1",),
                "",
                "232000000",
                "Subbase granular",
                "Agregados Rionegro (demo)",
                DOC.INVOICE,
                _URB_NAMES[6],
            ),
            _cost(
                110,
                K.MATERIALS,
                S.ITEM,
                ("3.2",),
                "",
                "355000000",
                "Concreto MR-41",
                "Concretos del Oriente (demo)",
                DOC.INVOICE,
                _URB_NAMES[6],
            ),
            _cost(
                130,
                K.LABOR,
                S.SELECTION,
                ("3.1", "3.2"),
                "3",
                "41000000",
                "Cuadrilla de vías (quincenas)",
                "Cuadrilla Zuluaga (demo)",
                DOC.COLLECTION_ACCOUNT,
            ),
            _cost(
                160,
                K.MATERIALS,
                S.ITEM,
                ("4.1",),
                "",
                "118000000",
                "Concreto para andenes",
                "Concretos del Oriente (demo)",
                DOC.INVOICE,
                _URB_NAMES[8],
            ),
            _cost(
                165,
                K.OTHER,
                S.CHAPTER,
                (),
                "1",
                "9800000",
                "Pólizas y permisos de vertimiento",
                "Aseguradora Demo",
                DOC.RECEIPT,
            ),
        ],  # fmt: skip
        payroll=_cost(
            0,
            K.PAYROLL,
            S.INDIRECT,
            (),
            "",
            "19800000",
            "Nómina de dirección de obra",
            "Nómina interna",
            DOC.PAYROLL,
        ),  # fmt: skip
        duplicate=_cost(
            90,
            K.MATERIALS,
            S.ITEM,
            ("2.2",),
            "",
            "11200000",
            "Anillos para pozos (factura duplicada)",
            "Prefabricados Demo SAS",
            DOC.INVOICE,
        ),  # fmt: skip
        draft=_cost(
            0,
            K.MATERIALS,
            S.ITEM,
            ("4.1",),
            "",
            "5400000",
            "Malla electrosoldada",
            "Ferretería Los Cerezos (demo)",
            DOC.INVOICE,
            _URB_NAMES[8],
        ),  # fmt: skip
        rejected=_cost(
            0,
            K.OTHER,
            S.INDIRECT,
            (),
            "",
            "980000",
            "Transporte de la comisión de topografía",
            "",
            DOC.RECEIPT,
        ),  # fmt: skip
        materials=[
            ("CEM-01", "Cemento gris 50 kg", "und", "Cementos"),
            ("SUB-01", "Subbase granular", "m3", "Agregados"),
            ("MAL-01", "Malla electrosoldada", "m2", "Aceros"),
            ("TUB-04", "Tubería PVC de 4 pulgadas", "ml", "Redes"),
        ],
        supplier=("Ferretería Los Cerezos (demo)", "999000303"),
        warehouses=("Almacén portería", "Acopio manzana C"),
        workers=(
            ("9999000301", "Rubén Zuluaga (demo)", "Oficial", "90000.00"),
            ("9999000302", "Gloria Agudelo (demo)", "Ayudante", "66000.00"),
            ("9999000303", "Iván Henao (demo)", "Oficial", "90000.00"),
            ("9999000304", "Patricia Montoya (demo)", "Ayudante", "66000.00"),
            ("9999000305", "Esteban Giraldo (demo)", "Ayudante", "66000.00"),
            ("9999000306", "Liliana Arango (demo)", "Ayudante", "66000.00"),
        ),
        timesheet_weeks=3,
        equipment=(
            "CAR",
            "Cargador compacto",
            "URB-CAR-01",
            "Minicargador 236D (demo)",
            "Cargue de sobrantes",
        ),  # fmt: skip
        trip=(
            "Subbase (demo)",
            "Planta Agregados Rionegro (demo)",
            "Urbanización Los Cerezos",
            "Volqueteros del Oriente (demo)",
            "DEM303",
        ),  # fmt: skip
        earthworks=ContractSpec(
            "Construcción del alcantarillado", "Redes Oriente SAS (demo)", ("152000", "3500000")
        ),
        amendment="Mayor longitud de colector por ajuste del diseño en la manzana C",
        piecework=ContractSpec(
            "Vaciado de losas de vía (destajo)", "Cuadrilla Zuluaga (demo)", ("14000",)
        ),
        networks=ContractSpec("Andenes y sardineles", "Urbanismos del Oriente (demo)", ("84000",)),
        pending=ContractSpec("Alumbrado público", "Electro Redes Demo SAS", ("3150000",)),
    ),
    directory=DirectorySpec(
        supervisor=EntitySpec("Interventoría Los Cerezos (demo)", "interventoria-cerezos.invalid"),
        client=EntitySpec("Constructora Los Cerezos (demo)", "cerezos.invalid"),
        supplier=EntitySpec("Concretos del Oriente (demo)", "concretos-oriente.invalid"),
        contact=(
            "Mauricio Salazar (demo)",
            "Interventor residente",
            "mauricio.salazar@interventoria-cerezos.invalid",
        ),
    ),
    color=(72, 150, 88),
    center=(6.152, -75.371),
    layer_name="Manzanas Los Cerezos (demo)",
    layer=[
        {
            "type": "Feature",
            "properties": {"nombre": f"Manzana {name}"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [west, 6.1510],
                        [west + 0.0012, 6.1510],
                        [west + 0.0012, 6.1522],
                        [west, 6.1522],
                        [west, 6.1510],
                    ]
                ],
            },
        }
        for name, west in (("A", -75.3728), ("B", -75.3712), ("C", -75.3696))
    ],  # fmt: skip
    equipment=[
        EquipmentSpec(
            "RET",
            "Retroexcavadora",
            "URB-RET-01",
            "Retroexcavadora 310 (demo)",
            "own",
            "John Deere",
            "310L",
            2019,
            (85000, 120000, 45000, 38000),
            "Excavación de zanjas",
            "2.1",
        ),
        EquipmentSpec(
            "CAN",
            "Apisonador",
            "URB-CAN-01",
            "Apisonador tipo canguro (demo)",
            "own",
            "Wacker",
            "BS60",
            2022,
            (12000, 15000, 6000, 30000),
            "Compactación de zanjas",
            "1.1",
        ),
        EquipmentSpec(
            "MIN",
            "Minicargador",
            "URB-MIN-01",
            "Minicargador alquilado (demo)",
            "rented",
            "Bobcat",
            "S650",
            2020,
            (40000, 60000, 20000, 32000),
            "Cargue de material",
            "3.1",
        ),
    ],  # fmt: skip
    sites=[
        ("URB-BOD", "Bodega portería", "warehouse", -0.0008, -0.0016),
        ("URB-ACO1", "Acopio de tubería, manzana A", "stockpile", 0.0, -0.0012),
        ("URB-ACO2", "Acopio de agregados, manzana C", "stockpile", 0.0, 0.0012),
        ("URB-FR1", "Frente manzana B", "work_front", 0.0001, 0.0),
    ],
    inspections=[
        "Prueba de presión de acueducto",
        "Pendiente de colector",
        "Espesor de losa",
        "Compactación de subbase",
    ],  # fmt: skip
)

PROFILES = [VIAL, EDIFICACION, URBANISMO]
