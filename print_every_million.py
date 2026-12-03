import sys
import platt_zeros

for n in range(1, 103801):
    Z = platt_zeros.zeros_starting_at_N(n * 1000000, 1)
    Z = list(Z)
    print (Z[0][0], Z[0][1])
    if n % 10 == 0:
        sys.stdout.flush()
