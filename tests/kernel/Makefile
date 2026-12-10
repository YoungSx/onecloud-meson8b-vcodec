# SPDX-License-Identifier: GPL-2.0
# Build separately against the target kernel; never part of the runtime package.
obj-m += meson8b-test-fence.o
obj-m += meson8b-test-cached.o
ifeq ($(CONFIG_ARM),y)
ifeq ($(CONFIG_KPROBES),y)
obj-m += meson8b-test-pool.o
endif
endif
