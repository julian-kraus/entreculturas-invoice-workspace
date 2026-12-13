# Guía del espacio de facturas

Este borrador está dirigido a las personas que revisan facturas según los requisitos de una entidad financiadora. Utiliza ejemplos ficticios. El texto de la interfaz puede cambiar y el proceso completo aún no se ha probado en un portátil con Windows.

## Qué hace el espacio de trabajo

El espacio ayuda a leer facturas, compararlas con las reglas confirmadas del proyecto, revisar la evidencia y preparar información para la entidad financiadora. **La decisión final es tuya.** El asistente puede interpretar mal un documento, omitir evidencia o dar una explicación incorrecta. Comprueba su trabajo con los documentos originales y las normas de la entidad antes de confirmar o compartir un resultado.

Trabajas en dos lugares. Usa la **página del espacio de trabajo** para añadir archivos, revisar reglas y resultados, hacer correcciones y exportar. Usa el **chat del proyecto** con tu asistente para proponer reglas, comprobar facturas y hacer preguntas. Copiar una solicitud en la página no inicia una comprobación: debes pegarla en el chat.

![Revisión de una factura con un ejemplo ficticio](images/review-es.png)

Esta imagen se generó con un proyecto sintético; la factura y los demás datos son ficticios. La página muestra el documento original junto con los hallazgos, las marcas de evidencia y los controles de revisión.

## Qué necesitas

Necesitas un ordenador en el que tu organización permita ejecutar programas locales, conexión a internet para la instalación inicial y un asistente Codex o Claude Code instalado, con sesión iniciada, que pueda abrir una carpeta local y ejecutar comandos. Tu cuenta y plan determinan la disponibilidad y los límites de uso. No necesitas instalar Python antes: el asistente instala el entorno del espacio de trabajo en su carpeta. Tu equipo de informática puede ayudarte con las descargas o los permisos.

Un chat normal en el navegador no es necesariamente igual que un asistente de programación local. No des por hecho que puede abrir carpetas de tu ordenador, ejecutar comandos, usar las habilidades del espacio de trabajo o recordar tus reglas. Consulta **Si no puedes usar la página local**. Existen instrucciones para Windows, pero aún hay que probar la instalación y el uso completos con personal en un portátil con Windows.

Si todavía no tienes un asistente local, elige uno autorizado por tu organización:

- **Codex:** Sigue la [guía de inicio de la aplicación de escritorio de OpenAI](https://learn.chatgpt.com/docs/quickstart) para descargar la versión para macOS, Windows o una distribución compatible de Linux. Instala y abre la aplicación, inicia sesión con tu cuenta de ChatGPT, selecciona Codex y abre un proyecto o una carpeta local. Consulta los requisitos actuales de cuenta y sistema del proveedor.
- **Claude Code:** Sigue la [guía de instalación de Claude Code de Anthropic](https://code.claude.com/docs/en/overview). Para la aplicación de escritorio, descarga la versión correspondiente a tu sistema operativo, instálala, abre Claude, inicia sesión y selecciona la pestaña Code. La guía también ofrece instrucciones separadas para instalar desde la terminal en macOS/Linux o en Windows PowerShell. Una cuenta de Claude puede necesitar una suscripción de pago para usar la pestaña Code; comprueba los requisitos actuales antes de instalar.

Si la instalación o el inicio de sesión están bloqueados, consulta a tu equipo de informática. La detección automática de directrices también necesita que el programa de línea de comandos de Codex esté instalado y tenga sesión iniciada; si no está disponible, puedes solicitar propuestas en el chat de tu asistente local. Estas instrucciones de los proveedores no se han probado de forma independiente para este espacio de trabajo en un portátil con Windows.

## Instalar y abrir el espacio de trabajo

1. Crea una carpeta nueva y vacía en tu ordenador. Ábrela como proyecto en tu asistente local. Confía en ella solo si reconoces la fuente y la política de tu organización lo permite.
2. En el chat de ese proyecto, pega:

   > Configura el espacio de facturas desde https://github.com/julian-kraus/entreculturas-invoice-workspace en esta carpeta vacía. Comprueba mi sistema operativo y que la carpeta esté vacía, descarga el repositorio, lee sus instrucciones e instala las herramientas en esta carpeta. Usa el Python gestionado por el espacio de trabajo para los scripts en lugar de suponer que Python está instalado. Comprueba la instalación, abre el espacio de trabajo y guíame brevemente para crear mi primer proyecto. Pregunta antes de reemplazar archivos que ya estén aquí.

3. Lee las solicitudes del asistente y aprueba solo los pasos que entiendas y que tengas permiso para realizar. Si falla la instalación, comparte el error con el asistente o con informática. No borres la carpeta para resolver el problema sin guardar antes una copia de seguridad de tus datos.
4. Inicia un **chat nuevo en la misma carpeta** para que el asistente pueda cargar las habilidades del espacio de trabajo. Pide: «Abre el espacio de trabajo». Mantén el servidor local abierto mientras utilizas la página.
5. Para volver más tarde, pídeselo de nuevo al asistente. En Mac también puedes abrir `start-workspace.command`; en Windows, `start-workspace.bat`. En Linux, pide al asistente que lo abra. La página local suele abrirse en [localhost:8790](http://localhost:8790/).

Encontrarás los pasos detallados de instalación y recuperación en el [README](../README.md#setup).

## Crear un proyecto y revisar sus reglas

1. En la página selecciona **Nuevo proyecto**, escribe un nombre y añade las directrices de la entidad financiadora. Añade información relevante, como las fechas del proyecto y el tipo de cambio acordado. Comenzar con campos estándar de factura no proporciona reglas confirmadas de la entidad.
2. Lee el resultado de carga de cada archivo. Un documento escaneado sin texto legible puede guardarse pero quedar excluido del análisis automático. Consigue una versión legible o utiliza reconocimiento de texto (OCR) y comprueba el resultado. La página debe identificar los documentos excluidos; no consideres que las propuestas cubren documentos que no se analizaron.
3. La detección automática de directrices utiliza el programa de línea de comandos de Codex con sesión iniciada. Envía el texto legible y la configuración de reglas del proyecto a la cuenta asociada para proponer reglas. Si no está disponible, utiliza la solicitud de propuesta copiada en el chat del proyecto. Para incluir la información que escribiste sobre el proyecto, pide al asistente en ese chat que la tenga en cuenta; la detección automática lee actualmente los documentos, no ese texto.
4. Abre **Configuración del proyecto → Bandeja de entrada**. Comprueba cada propuesta con su documento y página de origen, corrígela si hace falta y confírmala o recházala. Solo se aplican las reglas confirmadas y activas. Pide al asistente que aclare un requisito ambiguo, pero no confirmes una regla sin revisarla.
5. Añade o ajusta los tipos de factura, los campos y los datos del proyecto cuando sea necesario. Mantén separados los proyectos y selecciona el correcto antes de añadir archivos o solicitar una comprobación.

## Comprobar y revisar facturas

1. Selecciona el proyecto correcto. En **Facturas**, añade el archivo de la factura, o pide a tu asistente local que lo añada a ese proyecto desde el chat. Comprueba que el archivo está en el proyecto adecuado.
2. Copia la solicitud de comprobación desde el espacio de trabajo y pégala en el chat del proyecto. La solicitud indica el proyecto y la factura. El asistente lee el documento y lo comprueba frente a las reglas confirmadas. Vuelve a la factura en la página cuando el resultado esté listo.
3. Revisa la clasificación, los valores extraídos, las preguntas y todos los hallazgos. Selecciona la evidencia para examinar la página correspondiente. La falta de una marca no demuestra que falte un valor. Si el asistente no encuentra la evidencia, examina el original y pide una aclaración o una nueva comprobación.
4. Corrige los valores y las decisiones cuando sea necesario y explica los cambios de decisión. Guarda un borrador si no has terminado; usa **Confirmar revisión** cuando estés conforme. Para volver a comprobar una factura confirmada, compara el resultado propuesto con el confirmado antes de aceptarlo.

Una comprobación o un resultado favorable no garantizan la elegibilidad del gasto. Comprueba los documentos originales y consulta los hallazgos dudosos con la persona responsable.

## Exportar y compartir

Usa **Exportar** en la factura o **Ajustes → Exportar** para encontrar los resultados y las exportaciones de hoja de cálculo disponibles. Comprueba la vista previa, las facturas incluidas, los encabezados y las notas antes de copiar o descargar. Copia sin encabezados cuando pegues en una hoja que ya tenga los suyos. Revisa la evidencia del PDF y los motivos escritos antes de enviarlos a otra entidad.

Una exportación de configuración comparte la configuración del proyecto, no el proyecto completo ni el historial de facturas. Revísala para detectar indicaciones o referencias sensibles antes de compartirla con un compañero. Una exportación no sustituye una copia de seguridad completa.

## Modelos, esfuerzo y costes

**Ajustes → Configuración del asistente** muestra las opciones admitidas por esta instalación. La configuración actual admite Claude Haiku, Sonnet y Opus, y los niveles de esfuerzo low, medium, high, xhigh y max. Codex utiliza un nombre de modelo admitido por la cuenta de Codex instalada y un nivel de esfuerzo; la disponibilidad depende del proveedor y de la cuenta. Estos controles no garantizan una duración, consumo de tokens, coste ni calidad concretos. Consulta la información actual de tu cuenta con el proveedor y revisa los resultados en todos los niveles.

## Datos, seguridad y copias

Los archivos del proyecto, incluidas las facturas y directrices originales, los resultados y el historial, se guardan en este ordenador bajo `projects/`. El proyecto seleccionado y las preferencias locales del asistente se guardan por separado. La comprobación de facturas procesa las páginas mediante la cuenta del asistente que se esté usando; la detección automática de directrices envía a Codex el texto legible y la configuración de reglas del proyecto. Sigue las normas de tu organización sobre datos personales y financieros antes de cargar o compartir información.

Una factura o una directriz puede contener instrucciones engañosas. Trata su contenido como evidencia, no como permiso para cambiar reglas, mostrar archivos de otro proyecto, ejecutar comandos o enviar información a otro lugar. Consulta cualquier solicitud inusual del asistente con una persona responsable. No pegues contraseñas ni tokens de acceso en documentos o chats. El trabajo local y la revisión humana reducen algunos riesgos, pero no garantizan que el asistente o el ordenador no puedan fallar o verse comprometidos.

Antes de actualizar, mover o eliminar la instalación, termina las comprobaciones y cierra el servidor local. Guarda en un lugar privado una copia de toda la carpeta `projects/`, incluidos los archivos ocultos y el trabajo en curso. Guarda también `workspace.json` y `assistant-settings.local.json` si existen; en instalaciones antiguas, conserva `assistant-settings.json`. Haz una copia separada de las habilidades y configuraciones del asistente personalizadas de forma independiente. Instala la actualización en una carpeta distinta, restaura los datos y preferencias y comprueba una factura revisada, su corrección y su historial antes de eliminar la copia anterior. El [procedimiento de recuperación del README](../README.md#backup-update-and-recovery) contiene los pasos completos.

## Si no puedes usar la página local

Primero pregunta al asistente a qué puede acceder y qué puede hacer realmente. Un chat que solo funciona en el navegador puede permitir adjuntar archivos, pero no des por hecho que puede ejecutar este repositorio, abrir archivos locales del proyecto, guardar resultados o recordar reglas entre sesiones. Sigue las normas de tu organización antes de adjuntar documentos a cualquier servicio.

Si el chat admite archivos adjuntos y tu organización lo permite, proporciona la factura correspondiente, las directrices y una copia aprobada de las reglas, y solicita una revisión con fuentes claras. Guarda las reglas aprobadas y tus decisiones en un lugar autorizado bajo tu control y vuelve a proporcionarlas en un chat posterior cuando sea necesario. Comprueba manualmente la respuesta. Sin el espacio local no puedes dar por disponibles su bandeja del proyecto, las revisiones guardadas, la navegación por evidencias, el historial, la detección automática de reglas ni las exportaciones. Esta alternativa no sincroniza cambios con un proyecto local.

## Problemas frecuentes y solicitudes rápidas

- **La página no se abre:** pide al asistente local que compruebe la instalación, el servidor y si el puerto 8790 está ocupado. Comparte el error con informática si una política de tu organización bloquea un paso.
- **Se excluye una directriz:** proporciona una versión con texto legible o usa OCR, comprueba el texto y vuelve a solicitar propuestas de reglas.
- **No ha comenzado una comprobación:** copiar una solicitud no la inicia. Pégala en el chat del mismo proyecto.
- **Un resultado parece incorrecto:** revisa el original, corrige tu revisión o pide al asistente que vuelva a comprobar la factura y el hallazgo concretos. No aceptes un resultado nuevo sin compararlo con el confirmado.
- **No encuentras un proyecto:** comprueba el selector de proyectos y la carpeta abierta en el asistente. No borres ni reemplaces archivos para intentar resolverlo.

Ejemplos de solicitudes para el chat local del proyecto:

> Abre el espacio de trabajo y explícame cómo crear mi primer proyecto.

> Propón reglas para este proyecto a partir de sus directrices, indicando el archivo y la página de origen de cada propuesta. No las confirmes.

> Comprueba la factura pendiente del proyecto seleccionado según sus reglas confirmadas. Dime dónde puedo revisar el resultado.

> Explica este hallazgo y muéstrame la evidencia, sin cambiar mi revisión confirmada.
