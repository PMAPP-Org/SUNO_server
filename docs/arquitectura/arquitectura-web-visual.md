# Arquitectura funcional de SUNO Web

Este diagrama describe cómo se relacionan las ventanas de la plataforma, las herramientas compartidas y los grupos de acceso. Se concentra en la experiencia web bajo `/plataforma/`; el cliente móvil consume la API `/v1/` por una entrada separada.

```mermaid
flowchart TB
    classDef entry fill:#fff,stroke:#202020,stroke-width:1px,color:#202020
    classDef shell fill:#f8f1df,stroke:#c42b32,stroke-width:2px,color:#202020
    classDef general fill:#edf5f3,stroke:#39746b,color:#202020
    classDef management fill:#eef2f8,stroke:#46658a,color:#202020
    classDef project fill:#f6efe7,stroke:#9b6b3f,color:#202020
    classDef tool fill:#f7f7f4,stroke:#777,color:#202020
    classDef permission fill:#fff3d6,stroke:#b47b16,color:#202020
    classDef disabled fill:#eee,stroke:#aaa,color:#777,stroke-dasharray: 4 3
    classDef external fill:#f5ecf7,stroke:#7f4d87,color:#202020

    subgraph ENTRADAS[1. Entradas]
        PUBLICA[Página pública /]:::entry
        LOGIN[Ingreso /plataforma/ingresar/]:::entry
        MOVIL[Cliente móvil]:::entry
        ADMIN[Django Admin /admin/\nsolo personal autorizado]:::entry
        API[API /v1/]:::external
    end

    PUBLICA --> LOGIN
    LOGIN --> SHELL
    MOVIL --> API

    subgraph PLATAFORMA[2. Shell global de la plataforma]
        SHELL[Sesión + organización activa]:::shell
        TOPBAR[Barra superior\norganización · búsqueda · usuario]:::tool
        SIDEBAR[Barra lateral]:::shell
        SHELL --> TOPBAR
        SHELL --> SIDEBAR

        subgraph GENERAL[Grupo General]
            INICIO[Inicio / resumen]:::general
            PROYECTOS[Proyectos]:::general
            MAPA[Mapa OpenStreetMap]:::general
            ACTIVIDADES[Actividades]:::general
            REGISTROS[Registros de campo]:::general
            REPORTES[Reportes · próximamente]:::disabled
        end

        subgraph GESTION[Grupo Gestión]
            INVENTARIO[Inventario]:::management
            EQUIPOS[Equipos]:::management
            MATERIALES[Materiales]:::management
            CIERRES[Cierres]:::management
            TRABAJADORES[Trabajadores]:::management
            CORRESP[Correspondencia]:::management
            FORMULARIOS[Formularios · no habilitado]:::disabled
            CAPAS[Capas GIS]:::management
            ACCESOS[Usuarios y accesos]:::management
            ORGANIZACION[Organización]:::management
            BACKOFFICE[Administración]:::management
        end

        SIDEBAR --> GENERAL
        SIDEBAR --> GESTION
    end

    INICIO --> DASHBOARD[Dashboard\nindicadores · proyectos · mapa · actividad]:::general
    MAPA --> DASHBOARD
    ACTIVIDADES --> DASHBOARD
    REGISTROS --> DASHBOARD

    PROYECTOS --> LISTA_PROYECTOS[Listado de proyectos]:::project
    LISTA_PROYECTOS --> PROYECTO[Espacio de un proyecto]:::project

    subgraph ESPACIO_PROYECTO[3. Ventanas dentro de cada proyecto]
        CRONOGRAMA[Cronograma · Gantt · tareas\nhistorial · importación · XLSX]:::project
        PRESUPUESTOS[Presupuestos]:::project
        MATRIZ[Matriz de cantidades]:::project
        CONTROL[Control y avance]:::project
        FLUJO[Flujo de caja]:::project
        COSTOS[Libro de costos]:::project
        CONTRATOS[Contratos y actas]:::project
        MAT_OBRA[Materiales de obra]:::project
        TAREO[Tareo / mano de obra]:::project
        CORR_OBRA[Correspondencia de obra]:::project
        CIERRE_OBRA[Cierres mensuales]:::project
    end

    PROYECTO --> CRONOGRAMA
    PROYECTO --> PRESUPUESTOS
    PROYECTO --> MATRIZ
    PROYECTO --> CONTROL
    PROYECTO --> FLUJO
    PROYECTO --> COSTOS
    PROYECTO --> CONTRATOS
    PROYECTO --> MAT_OBRA
    PROYECTO --> TAREO
    PROYECTO --> CORR_OBRA
    PROYECTO --> CIERRE_OBRA

    subgraph HERRAMIENTAS[4. Herramientas compartidas]
        LISTAS[Listas y filtros]:::tool
        DETALLE[Detalle]:::tool
        FORMULARIO[Crear / editar]:::tool
        PEEK[Ventana rápida “peek”\nsin abandonar el contexto]:::tool
        APROBACION[Aprobar · rechazar · reversar]:::tool
        ARCHIVOS[Importar / exportar\nXLSX · PDF · XML · adjuntos]:::tool
        OSM[Mapa base OpenStreetMap\nzoom · desplazamiento · marcadores]:::external
        BUSCADOR[Búsqueda global y por módulo]:::tool
    end

    GENERAL --> HERRAMIENTAS
    GESTION --> HERRAMIENTAS
    ESPACIO_PROYECTO --> HERRAMIENTAS
    MAPA --> OSM
    TOPBAR --> BUSCADOR
    LISTAS --> DETALLE --> FORMULARIO
    DETALLE -. apertura contextual .-> PEEK

    subgraph PERMISOS[5. Grupos y permisos]
        MEMBRESIA[Rol general de membresía\nPropietario · Administrador · Supervisor\nAgente de campo · Observador]:::permission
        SECCION[Rol por sección\nGestor · Revisor · Colaborador · Consulta\nroles especializados de Equipos e Inventario\nAdministrador de accesos]:::permission
        ALCANCE[Alcance\ntoda la organización o proyectos seleccionados]:::permission
        CAPACIDADES[Capacidades\nleer · crear · actualizar · borrar\nrevisar · aprobar · rechazar · reversar\nasignar · importar · exportar · programar]:::permission
        MEMBRESIA --> SECCION --> ALCANCE --> CAPACIDADES
    end

    PERMISOS -. define qué entradas aparecen .-> SIDEBAR
    PERMISOS -. habilita acciones .-> HERRAMIENTAS

    subgraph DATOS[6. Servicios y datos]
        DJANGO[Vistas y plantillas Django]:::external
        SERVICIOS[Servicios · políticas · auditoría]:::external
        POSTGRES[(PostgreSQL\ndatos aislados por organización)]:::external
        STORAGE[(Almacenamiento de adjuntos)]:::external
        TILES[Servidor de teselas OSM]:::external
        DJANGO --> SERVICIOS --> POSTGRES
        SERVICIOS --> STORAGE
        OSM --> TILES
    end

    DASHBOARD --> DJANGO
    ESPACIO_PROYECTO --> DJANGO
    GESTION --> DJANGO
```

## Cómo leerlo

- Las flechas continuas representan navegación o apertura de una ventana.
- Las flechas punteadas representan reglas que condicionan lo visible o permitido.
- **General** agrupa consulta diaria y trabajo de campo.
- **Gestión** agrupa módulos administrativos y operativos especializados.
- El **espacio de proyecto** concentra las ventanas cuyo URL y datos dependen de una obra concreta.
- Los permisos se calculan por membresía, sección, alcance y capacidad; por eso dos personas de la misma organización pueden ver menús y botones diferentes.

