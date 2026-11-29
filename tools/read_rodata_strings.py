with open("tools/networkaudiod_amd64", "rb") as f:
    data = f.read()

# Let's inspect rodata around 0x62b00 - 0x63500
offset = 0x62b00
chunk = data[offset:offset+2500]
import re
strings = re.findall(b"[\x20-\x7e]{2,}", chunk)
for s in strings:
    print(s.decode('latin1'))
