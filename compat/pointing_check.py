"""Check parsed synthetic MW4 pointing fields against expected simulator state."""
import math


def pointing_matches(site, ra_hours, dec_degrees, pier_side):
    return (site.status == 0 and not site.statusSlew and site.statusSat == "E" and site.pierside == pier_side and
            math.isclose(site.raJNow.hours, ra_hours, abs_tol=1e-6) and
            math.isclose(site.decJNow.degrees, dec_degrees, abs_tol=1e-6) and
            math.isclose(site.angularPosRA.degrees, ra_hours * 15, abs_tol=1e-6) and
            math.isclose(site.angularPosDEC.degrees, dec_degrees, abs_tol=1e-6))
