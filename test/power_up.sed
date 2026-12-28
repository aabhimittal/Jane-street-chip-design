# Gives the vendor's storage cells a start value; see POWER_UP in the Makefile
/^primitive ihp_dff_r /,/^endprimitive/ s/^\ttable/\ttable\n\t\t? x * ? ? : ? : -;\n\t\t? (x0) x ? ? : ? : -;/
/^\treg q;/,/^\ttable/ s/^\ttable/\tinitial q = 1'bPOWER_UP;\n\ttable/
