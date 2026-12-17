from astropy.io import fits
from datetime import datetime
import numpy as np

def _as_float(reading):
    """Number inside a camera temperature reading: 12.5, (True, 12.5), "-19.9, 2"; nan if there is none."""
    if isinstance(reading, (tuple, list)):
        reading = reading[-1]
    if isinstance(reading, str):
        reading = reading.split(",")[0]
    try:
        return float(reading)
    except (TypeError, ValueError):
        return float("nan")


def capture(cam, nframes, file=f"test.fits"):#:%Y%m%d-%H%M%S
    if file.split(".")[-1]!="fits":
        file = file+".fits"
    
    temps = []
    timeStart = datetime.now()
    exptime = cam.getExptime()
    print(exptime)

    temps.append(_as_float(cam.getTemp()))
    buffer = cam.getImages(nframes)
    
    timeStop = datetime.now()
    # Write to fits
    hdr = fits.Header()
    hdr['TIME-OBS']= (f"{timeStart:%Y-%m-%d %H:%M}", "Starting Time of Observation (local time)")
    hdr['TIME-END']= (f"{timeStop:%Y-%m-%d %H:%M}", "End Time of Observation (local time)")
    temps = [t for t in temps if not np.isnan(t)] or [float("nan")]
    hdr['TEMP-DET']= (f"{np.mean(temps)}", "Detector Temperature in Celsius")
    hdr['TEMP-SET']= (f"{cam.getTempSetpoint()}", "Cooling Setpoint in Celsius")
    hdr['TEMP-MIN']= (f"{np.min(temps)}", "Minimum Temperature Reached in Celcius")
    hdr['TEMP-MAX']= (f"{np.max(temps)}", "Maximum Temperature Reached in Celcius")
    hdr['FPS']= (f"{cam.getFps()}", "Framerate in Hz")
    hdr['EXPTIME']= (f"{cam.getExptime()}", "Exposure Time in Milliseconds")
    hdr['GAIN']= (f"{cam.getGain()}", "Camera Gain Setting")
    hdr['ROI']= (f"{cam.getRoi()}", "Region of Interest Setting [status, x0, y0, width, height]")
    hdr['CAM_NAME']= (f"{cam.name}", "Camera Name")
    try:
        hdr['BADPX_CR']= (f"{cam.getBadpx()}", "State of Bad Pixel Correction")
    except:
        pass
    hdu = fits.PrimaryHDU(data=buffer,header=hdr)
    hdu.writeto(file, overwrite=True)
    return 1