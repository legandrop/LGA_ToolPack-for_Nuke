"""
Pruebas de la migracion del .ini viejo del Media Manager (sin Nuke ni Qt).

Los destinos historicos de [CopyOptions] apuntaban a la carpeta de task del
shot. Esa carpeta se escribio con distintos casos segun la epoca (`Comp/`,
`comp/`), y los dos tienen que caer en la misma location de fabrica.
"""

import configparser
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py"))

import LGA_MediaManager_config as mm_config


def _legacy_config(subdirs):
    config = configparser.ConfigParser(interpolation=None)
    config["CopyOptions"] = {}
    for indice, (nombre, ruta) in enumerate(subdirs, start=1):
        config["CopyOptions"]["copy_%d_button_text" % indice] = nombre
        config["CopyOptions"]["copy_%d_subdirectory" % indice] = ruta
    return config


class TestDestinosViejosSinCaso(unittest.TestCase):
    def _nombres_y_rutas(self, subdirs):
        locations = mm_config._migrate_locations(_legacy_config(subdirs), 2)
        return [(l["name"], l["path"]) for l in locations]

    def test_comp_con_mayuscula_cae_en_las_de_fabrica(self):
        resultado = self._nombres_y_rutas(
            [("&Assets", "Comp/0_assets"), ("&Prerenders", "Comp/2_prerenders")]
        )
        self.assertIn(("Assets", "../*assets*"), resultado)
        self.assertIn(("Prerenders", "../*prerenders*"), resultado)

    def test_comp_en_minuscula_da_lo_mismo(self):
        self.assertEqual(
            self._nombres_y_rutas(
                [("&Assets", "Comp/0_assets"), ("&Prerenders", "Comp/2_prerenders")]
            ),
            self._nombres_y_rutas(
                [("&Assets", "comp/0_assets"), ("&Prerenders", "comp/2_prerenders")]
            ),
        )

    def test_no_se_duplican_las_filas(self):
        resultado = self._nombres_y_rutas([("&Assets", "Comp/0_assets")])
        self.assertEqual(1, [n for n, _r in resultado].count("Assets"))


if __name__ == "__main__":
    unittest.main()
