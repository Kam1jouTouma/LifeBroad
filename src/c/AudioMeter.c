#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mmdeviceapi.h>
#include <endpointvolume.h>
#include <audioclient.h>
#include <math.h>
#include <stdlib.h>
#include <wchar.h>

// Some MinGW-w64 headers only forward-declare this SDK interface.
#ifndef __IAudioMeterInformation_INTERFACE_DEFINED__
typedef struct IAudioMeterInformationVtbl {
    HRESULT (STDMETHODCALLTYPE *QueryInterface)(IAudioMeterInformation *, REFIID, void **);
    ULONG (STDMETHODCALLTYPE *AddRef)(IAudioMeterInformation *);
    ULONG (STDMETHODCALLTYPE *Release)(IAudioMeterInformation *);
    HRESULT (STDMETHODCALLTYPE *GetPeakValue)(IAudioMeterInformation *, float *);
    HRESULT (STDMETHODCALLTYPE *GetMeteringChannelCount)(IAudioMeterInformation *, UINT *);
    HRESULT (STDMETHODCALLTYPE *GetChannelsPeakValues)(IAudioMeterInformation *, UINT32, float *);
    HRESULT (STDMETHODCALLTYPE *QueryHardwareSupport)(IAudioMeterInformation *, DWORD *);
} IAudioMeterInformationVtbl;

struct IAudioMeterInformation {
    const IAudioMeterInformationVtbl *lpVtbl;
};
#endif

static const IID audio_meter_iid = {
    0xc02216f6, 0x8c67, 0x4b5b, {0x9d, 0x00, 0xd0, 0x08, 0xe7, 0x3e, 0x00, 0x64}
};

typedef struct AudioMeter {
    EDataFlow flow;
    IMMDeviceEnumerator *enumerator;
    LPWSTR endpoint_id;
    IAudioMeterInformation *peak_meter;
    IAudioEndpointVolume *volume;
    IAudioClient *input;
    IAudioCaptureClient *capture;
} AudioMeter;

static void clearEndpoint(AudioMeter *meter) {
    if (meter->input != NULL) {
        IAudioClient_Stop(meter->input);
        IAudioCaptureClient_Release(meter->capture);
        IAudioClient_Release(meter->input);
        meter->capture = NULL;
        meter->input = NULL;
    }
    if (meter->volume != NULL) {
        IAudioEndpointVolume_Release(meter->volume);
        meter->volume = NULL;
    }
    if (meter->peak_meter != NULL) {
        meter->peak_meter->lpVtbl->Release(meter->peak_meter);
        meter->peak_meter = NULL;
    }
    CoTaskMemFree(meter->endpoint_id);
    meter->endpoint_id = NULL;
}

// An idle capture endpoint can report successful zero peaks until a stream runs.
static int startInput(AudioMeter *meter, IMMDevice *device) {
    IAudioClient *client = NULL;
    IAudioCaptureClient *capture = NULL;
    WAVEFORMATEX *format = NULL;
    const REFERENCE_TIME buffer_time = 200 * 10000;  // 200 ms for the 50 ms poll
    HRESULT hr = IMMDevice_Activate(device, &IID_IAudioClient, CLSCTX_INPROC_SERVER,
                                    NULL, (void **)&client);
    if (FAILED(hr)) return 0;
    hr = IAudioClient_GetMixFormat(client, &format);
    if (SUCCEEDED(hr)) {
        hr = IAudioClient_Initialize(client, AUDCLNT_SHAREMODE_SHARED, 0, buffer_time, 0, format, NULL);
    }
    CoTaskMemFree(format);
    if (SUCCEEDED(hr)) hr = IAudioClient_GetService(client, &IID_IAudioCaptureClient, (void **)&capture);
    if (SUCCEEDED(hr)) hr = IAudioClient_Start(client);
    if (FAILED(hr)) {
        if (capture != NULL) IAudioCaptureClient_Release(capture);
        IAudioClient_Release(client);
        return 0;
    }
    meter->input = client;
    meter->capture = capture;
    return 1;
}

// Discard packets without reading their contents. Only the endpoint meter supplies values.
static HRESULT drainInput(IAudioCaptureClient *capture) {
    int ready = 0;
    for (;;) {
        BYTE *unused = NULL;
        UINT32 frames;
        DWORD flags;
        HRESULT hr = IAudioCaptureClient_GetBuffer(capture, &unused, &frames, &flags, NULL, NULL);
        if (hr == AUDCLNT_S_BUFFER_EMPTY) return ready ? S_OK : S_FALSE;
        if (FAILED(hr)) return hr;
        hr = IAudioCaptureClient_ReleaseBuffer(capture, frames);
        if (FAILED(hr)) return hr;
        ready = 1;
    }
}

// The caller must open, refresh, read and close on the same thread.
static int openMeter(void **out, EDataFlow flow) {
    if (out == NULL) return 0;
    *out = NULL;

    AudioMeter *meter = calloc(1, sizeof(*meter));
    if (meter == NULL) return 0;

    if (FAILED(CoInitializeEx(NULL, COINIT_MULTITHREADED))) {
        free(meter);
        return 0;
    }

    meter->flow = flow;
    *out = meter;
    return 1;
}

__declspec(dllexport) int __cdecl AudioMeterOpen(void **out) {
    return openMeter(out, eRender);
}

__declspec(dllexport) int __cdecl AudioMeterOpenInput(void **out) {
    return openMeter(out, eCapture);
}

__declspec(dllexport) int __cdecl AudioMeterRefresh(void *handle) {
    AudioMeter *meter = handle;
    if (meter == NULL) return 0;

    void *object = NULL;
    if (meter->enumerator == NULL) {
        if (FAILED(CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_INPROC_SERVER,
                                    &IID_IMMDeviceEnumerator, &object))) return 0;
        meter->enumerator = object;
    }

    IMMDevice *device = NULL;
    if (FAILED(IMMDeviceEnumerator_GetDefaultAudioEndpoint(meter->enumerator, meter->flow, eMultimedia, &device))) {
        clearEndpoint(meter);
        IMMDeviceEnumerator_Release(meter->enumerator);
        meter->enumerator = NULL;
        return 0;
    }

    LPWSTR endpoint_id = NULL;
    if (FAILED(IMMDevice_GetId(device, &endpoint_id))) {
        clearEndpoint(meter);
        IMMDevice_Release(device);
        return 0;
    }

    if (meter->endpoint_id == NULL || wcscmp(meter->endpoint_id, endpoint_id) != 0) {
        clearEndpoint(meter);
        if (SUCCEEDED(IMMDevice_Activate(device, &audio_meter_iid, CLSCTX_INPROC_SERVER, NULL, &object))) {
            meter->peak_meter = object;
            if (meter->flow == eCapture && !startInput(meter, device)) {
                clearEndpoint(meter);
            } else {
                meter->endpoint_id = endpoint_id;
                endpoint_id = NULL;
            }
        }
    }

    if (meter->peak_meter != NULL && meter->volume == NULL &&
        SUCCEEDED(IMMDevice_Activate(device, &IID_IAudioEndpointVolume, CLSCTX_INPROC_SERVER, NULL, &object))) {
        meter->volume = object;
    }

    CoTaskMemFree(endpoint_id);
    IMMDevice_Release(device);
    return meter->peak_meter != NULL;
}

__declspec(dllexport) int __cdecl AudioMeterRead(void *handle, float *peak) {
    if (peak == NULL) return 0;
    *peak = 0.0f;

    AudioMeter *meter = handle;
    if (meter == NULL || meter->peak_meter == NULL) return 0;

    if (meter->capture != NULL) {
        HRESULT status = drainInput(meter->capture);
        if (status == S_FALSE) return -1;  // No packet yet. Keep the stream open.
        if (FAILED(status)) {
            clearEndpoint(meter);
            return 0;
        }
    }

    float value = 0.0f;
    if (FAILED(meter->peak_meter->lpVtbl->GetPeakValue(meter->peak_meter, &value))) {
        clearEndpoint(meter);
        return 0;
    }
    if (!isfinite(value)) return 0;

    // Endpoint peaks are measured before endpoint volume and mute are applied.
    if (meter->volume != NULL) {
        BOOL muted = FALSE;
        HRESULT result = IAudioEndpointVolume_GetMute(meter->volume, &muted);
        if (FAILED(result)) {
            IAudioEndpointVolume_Release(meter->volume);
            meter->volume = NULL;
        } else if (muted) {
            return 1;
        }
    }

    if (value > 0.0f) *peak = value > 1.0f ? 1.0f : value;
    return 1;
}

__declspec(dllexport) void __cdecl AudioMeterClose(void *handle) {
    AudioMeter *meter = handle;
    if (meter == NULL) return;

    clearEndpoint(meter);
    if (meter->enumerator != NULL) IMMDeviceEnumerator_Release(meter->enumerator);
    free(meter);
    CoUninitialize();
}
