# SPDX-License-Identifier: MIT
project('libspa-libcamera', 'c', 'cpp', default_options : ['cpp_std=gnu++20'])

plugin = get_option('plugin_src')
sdk = get_option('camera_sdk')
cpp = meson.get_compiler('cpp')
configure_file(output : 'config.h', configuration : configuration_data())

# libcamera-source.cpp includes libcamera-utils.cpp.
shared_module('spa-libcamera',
    plugin / 'libcamera.c',
    plugin / 'libcamera-manager.cpp',
    plugin / 'libcamera-device.cpp',
    plugin / 'libcamera-source.cpp',
    include_directories : include_directories(get_option('spa_include'), sdk / 'include/libcamera'),
    dependencies : [
        dependency('threads'),
        cpp.find_library('camera', dirs : sdk / 'lib'),
        cpp.find_library('camera-base', dirs : sdk / 'lib'),
    ],
    install : true,
    install_dir : get_option('libdir') / 'spa-0.2/libcamera')
