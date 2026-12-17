/*
 * Minimal stand-in for Princeton Instruments' libpicam, for tests without hardware.
 * Only what is needed to exercise library loading, error handling and camera enumeration is
 * implemented; every other exported function (generated stubs) just returns PicamError_None (0).
 *
 * Behaviour is controlled through environment variables so one binary serves several tests:
 *   MOCK_PICAM_NUM_CAMERAS   number of cameras to report (default 1)
 *   MOCK_PICAM_INIT_ERROR    if set, Picam_InitializeLibrary returns this error code
 */
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

typedef int piint;
typedef int pibln;

typedef struct {
    piint model;
    piint computer_interface;
    char sensor_name[64];
    char serial_number[64];
} PicamCameraID;

static int initialized = 0;

int Picam_InitializeLibrary(void) {
    const char *err = getenv("MOCK_PICAM_INIT_ERROR");
    if (err) return atoi(err);
    initialized = 1;
    return 0;
}
int Picam_UninitializeLibrary(void) { initialized = 0; return 0; }
int Picam_IsLibraryInitialized(pibln *inited) { *inited = initialized; return 0; }

int Picam_GetVersion(piint *major, piint *minor, piint *distribution, piint *released) {
    *major = 5; *minor = 99; *distribution = 0; *released = 0;
    return 0;
}

/* Strings handed out here are released through Picam_DestroyString, as in the real library. */
int Picam_GetEnumerationString(piint type, piint value, const char **s) {
    char buf[64];
    snprintf(buf, sizeof buf, "Mock enum %d:%d", type, value);
    *s = strdup(buf);
    return 0;
}
int Picam_DestroyString(const char *s) { free((void *)s); return 0; }

int Picam_GetAvailableCameraIDs(PicamCameraID **id_array, piint *id_count) {
    const char *n = getenv("MOCK_PICAM_NUM_CAMERAS");
    int count = n ? atoi(n) : 1;
    *id_count = count;
    if (count <= 0) { *id_array = NULL; return 0; }
    PicamCameraID *ids = calloc((size_t)count, sizeof *ids);
    for (int i = 0; i < count; i++) {
        ids[i].model = 41;               /* PicamModel_Pixis400BR */
        ids[i].computer_interface = 1;   /* PicamComputerInterface_Usb2 */
        snprintf(ids[i].sensor_name, sizeof ids[i].sensor_name, "Mock Sensor %d", i);
        snprintf(ids[i].serial_number, sizeof ids[i].serial_number, "MOCK%04d", i + 1);
    }
    *id_array = ids;
    return 0;
}
int Picam_GetUnavailableCameraIDs(PicamCameraID **id_array, piint *id_count) {
    *id_array = NULL; *id_count = 0; return 0;
}
int Picam_DestroyCameraIDs(PicamCameraID *id_array) { free(id_array); return 0; }

/* ---- generated stubs for all other symbols are appended below by build_mock.py ---- */
