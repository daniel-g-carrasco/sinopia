# Example ramdisk description: gen_init_cpio syntax, sources relative to this file.
dir dev 0755 0 0
nod dev/null 0666 0 0 c 1 3
nod dev/console 0600 0 5 c 5 1

dir bin 0755 0 0
slink bin/init ../init 0777 0 0
file init init 0750 0 2000
