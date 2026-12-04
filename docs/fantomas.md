# Elección del maniquí según el paciente

Sin TC del paciente, DermaDose puede calcular sobre un maniquí computacional
elegido y escalado con los datos del paciente, con el método que describe
Bayer para Radimetrics (documento G.COM.RI.11.2016.0811, «Selección del fantoma
para dosis en piel», 2016).

```
python -m skindose_verifier.example_runner CARPETA --mesh fantoma [--sexo M|F] [--edad-anios 45]
    [--estatura-cm 170] [--peso-kg 82] [--diametro-cm 30] [--biblioteca-fantomas biblioteca.json]
```

En el lanzador interactivo es la opción 3 de la superficie.

## Reglas

1. **Grupo de edad:** recién nacido, lactante, 4, 8 y 12 años (fantomas sin
   sexo) o adulto (15 años o más). Bayer no da los límites entre grupos;
   DermaDose asigna el grupo cuya edad representativa (0, 1, 4, 8, 12) está
   más cerca, y adulto desde los 15 años o si no se conoce la edad.
2. **Sexo:** en adultos, fantoma femenino si el paciente es mujer y masculino
   en cualquier otro caso.
3. **Estatura y peso:** todos los fantomas del grupo se escalan en 3D a la
   estatura del paciente (factor s = estatura del paciente / estatura del
   fantoma; la masa escala con s³) y se elige el de masa escalada más próxima
   al peso. En un empate, el más pequeño.
4. **Estatura y diámetro, sin peso:** igual, con el diámetro efectivo
   escalado (diámetro del círculo con el área de la sección a la altura del
   ombligo; escala con s).
5. **Sin datos suficientes:** el fantoma de referencia del grupo, sin escalar.
6. **Brazos:** abajo por defecto; arriba si la descripción del estudio lo dice
   o en protocolos CHEST, ABD, THOR y PEL; abajo en HEAD, NECK y ORBIT.

Sexo, edad, estatura, peso y descripción del estudio se leen de la cabecera
DICOM del RDSR (PatientSex, PatientAge, PatientSize, PatientWeight,
StudyDescription…). Un RDSR anonimizado no suele traerlos: se dan con las
opciones de la línea de comandos, que tienen prioridad.

El maniquí escalado se escribe en `CARPETA/fantoma/` (STL y JSON con la
elección completa) y se coloca en el tablero igual que el XCAT: anclaje en la
línea media posterior de los hombros, colchoneta y distancia cabecera–hombros
del perfil del equipo, y apoyo de la espalda sobre la colchoneta.

## Biblioteca

`skindose_verifier/data/fantomas/biblioteca.json` lista las mallas
disponibles. DermaDose incluye solo el XCAT adulto masculino de percentil 50
(176,4 cm; 73,8 kg estimados del volumen de la malla). La biblioteca de
Radimetrics tiene 31 fantomas, cada uno con brazos arriba y abajo: cinco
complexiones por grupo de edad y sexo, de 35 a 176 cm. Para usarla completa
hay que añadir esas mallas (por ejemplo, de la familia UF/NCI o de los
maniquíes de referencia ICRP 145) en un fichero con este formato:

```json
{"phantoms": [
  {"id": "AM_176_86", "description": "Adulto masculino, 176 cm, 86 kg", "sex": "M", "age_group": "adult",
   "reference": false, "height_cm": 176, "mass_kg": 86, "diameter_cm": 33, "arms": "down",
   "mesh": "mallas/am_176_86.stl", "source": "…"}
]}
```

`sex` es `M`, `F` o `neutral`; `age_group`, uno de `newborn`, `infant`, `4y`,
`8y`, `12y`, `adult`; `arms`, `up` o `down`. Cada malla debe ser cerrada, en LPS
y mm, con un JSON homónimo que dé `posterior_shoulder_midline_mm`. Si al grupo
le falta una variante de brazos, se usa la disponible con un aviso; si falta el
grupo entero, el cálculo se detiene.
