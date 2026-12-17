"""``fitting.py``: spot-position finding and image helpers used by AlignmentViewer (pure numpy / scipy / astropy)."""
import numpy as np
import pytest

import cameras
import fitting


def spot(shape=(240, 260), y0=100.3, x0=150.7, sigma=6.0, amplitude=1000.0):
    y, x = np.mgrid[:shape[0], :shape[1]]
    return amplitude * np.exp(-((y - y0) ** 2 + (x - x0) ** 2) / (2 * sigma ** 2))


# --------------------------------------------------------------------------------------------- centre of mass
def test_com_finds_the_spot():
    assert fitting.com(spot()) == (pytest.approx(100.3, abs=1e-6), pytest.approx(150.7, abs=1e-6))


def test_com_with_a_window_around_the_peak():
    y, x = fitting.com(spot(), img_radius=20)
    assert (y, x) == (pytest.approx(100.3, abs=0.05), pytest.approx(150.7, abs=0.05))


def test_com_window_ignores_a_distant_second_spot():
    img = spot(y0=100, x0=100) + 0.5 * spot(y0=200, x0=220)
    y, x = fitting.com(img, img_radius=15)
    assert (y, x) == (pytest.approx(100, abs=0.1), pytest.approx(100, abs=0.1))
    y, x = fitting.com(img)                                     # whole frame: pulled towards the second spot
    assert y > 110 and x > 110


def test_com_window_larger_than_the_distance_to_the_edge():
    img = spot(shape=(100, 100), y0=37.8, x0=44.3)
    y, x = fitting.com(img, img_radius=100)
    assert (y, x) == (pytest.approx(37.8, abs=0.5), pytest.approx(44.3, abs=0.5))


# --------------------------------------------------------------------------------------------- gaussian fit
def test_gaussian_fit_finds_the_spot_without_cropping():
    y, x = fitting.gaussian(spot(), img_radius=None)
    assert (y, x) == (pytest.approx(100.3, abs=0.01), pytest.approx(150.7, abs=0.01))


def test_gaussian_fit_in_a_crop_around_the_peak():
    # a broad beam like the starting guess (sigma 150 px) assumes
    img = spot(shape=(400, 400), y0=210.4, x0=190.2, sigma=40.0)
    y, x = fitting.gaussian(img, img_radius=100)
    assert (y, x) == (pytest.approx(210.4, abs=0.01), pytest.approx(190.2, abs=0.01))


def test_gaussian_fit_uses_the_median_of_a_frame_stack():
    img = spot(shape=(400, 400), y0=210.4, x0=190.2, sigma=40.0)
    noisy = np.stack([img, img + 1e5 * (np.arange(img.size).reshape(img.shape) % 7 == 0), img])
    y, x = fitting.gaussian(noisy, img_radius=None)
    assert (y, x) == (pytest.approx(210.4, abs=0.05), pytest.approx(190.2, abs=0.05))


def test_gaussian_fit_matches_the_demo_cameras_spot():
    cam = cameras.DemoCam()
    y, x = fitting.gaussian(cam.getImage(), img_radius=None)
    assert (y, x) == (pytest.approx(cam.spot_y, abs=0.05), pytest.approx(cam.spot_x, abs=0.05))


def test_gaussian_fit_with_default_settings_on_the_demo_camera():
    cam = cameras.DemoCam()
    y, x = fitting.gaussian(cam.getImage())                # img_radius defaults to 100 on a 100 px image
    assert (y, x) == (pytest.approx(cam.spot_y, abs=1), pytest.approx(cam.spot_x, abs=1))


def test_gaussian_old_returns_x_and_y_for_a_clean_spot():
    pos = fitting.gaussian_old(spot(shape=(150, 150), y0=70.0, x0=80.0, sigma=12.0, amplitude=100.0))
    assert len(pos) == 2


# ------------------------------------------------------------------------------------------------- helpers
def test_binning_averages_blocks():
    arr = np.arange(16.0).reshape(4, 4)
    np.testing.assert_allclose(fitting.binning(arr, 2), [[2.5, 4.5], [10.5, 12.5]])
    assert fitting.binning(arr, 1).shape == (4, 4)


def test_binning_drops_nothing_when_the_size_divides_evenly():
    assert fitting.binning(np.ones((8, 12)), 4).shape == (2, 3)


def test_pil_binning_reduces_the_image():
    out = fitting._binning(np.arange(16).reshape(4, 4), 2)
    assert out.shape == (2, 2) and out.dtype == np.uint8


def test_fourier_filter_negative_radius_is_a_noop():
    img = spot()
    assert fitting._fourier_filtering(img, radius=-1) is img


def test_fourier_filter_removes_high_frequencies():
    rng = np.random.default_rng(0)
    img = spot(sigma=20.0) + rng.normal(0, 5, (240, 260))
    out = fitting._fourier_filtering(img, radius=10)
    assert out.shape == img.shape and out.dtype == np.float64
    assert out.std() < img.std()                                 # noise smoothed away
    assert np.unravel_index(out.argmax(), out.shape) == pytest.approx((100, 151), abs=3)


def test_gaussian_filter_smooths():
    img = np.zeros((41, 41))
    img[20, 20] = 1.0
    out = fitting._gaussian_filter(img, sigma=3)
    assert out.max() < 0.1 and out.sum() == pytest.approx(1.0, rel=1e-3)


def test_gaussian_model_evaluation_flattens():
    xy = np.array(np.meshgrid(np.arange(5), np.arange(4)))
    values = fitting._eval_gaussian(xy, 2, 1, 3.0, 1.0, 1.0, 0.0)
    assert values.shape == (20,) and values.max() == pytest.approx(3.0)
