# GStreamer OpenGL patch

The patch changes [gstglcontext_egl.c in GStreamer 1.28.5](https://github.com/GStreamer/gstreamer/blob/1.28.5/subprojects/gst-plugins-base/gst-libs/gst/gl/egl/gstglcontext_egl.c)
(Copyright 2013 Sebastian Dröge, GNU Library GPL version 2 or later).
Sinopia distributes the change under the [GNU Lesser General Public License
version 2.1 or later](../../LICENSES/LGPL-2.1-or-later.txt).

[gstgl.sh](../gstgl.sh) applies the patch to the openSUSE source package and
rebuilds it. [gstgl-install.sh](../gstgl-install.sh) installs the result.
