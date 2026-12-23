import os
import glob
from collections import deque
import numpy as np
import pandas as pd
from scipy.special import factorial
from scipy.stats import mode
from scipy.fft import rfftfreq, rfft
from scipy.signal import find_peaks
from scipy.signal import correlate
from scipy.signal import butter, iirnotch, sosfilt, tf2sos

# 1. Setup Parameters
fs = 2000
window_ms = 200
window_size = int((window_ms/1000)*fs)
long_window_ms = 1500
long_window_size = int((long_window_ms/1000)*fs)
half_long = long_window_size // 2
overlap = 0.5
step = int(window_size * (1 - overlap))
envelope_rate = 20
min_period_s = 0.5
max_period_s = 1.5

# Master storage
all_features = []

file_patterns = [
    "Data/Raw/P*_S*/*_swallow_water*.csv",
    "Data/Raw/P*_S*/*_swallow_banana*.csv",
    "Data/Raw/P*_S*/*_swallow_dry*.csv",
    "Data/Raw/P*_S*/*_cough.csv",
    "Data/Raw/P*_S*/*_speech.csv"

]

# Update 12/22/26: Switch to Raw files and run our own bandpass filter
def clean(x, mains, fs=2000):
    bp = butter(4, [20, 450], 'bandpass', fs=fs, output='sos')
    notch = tf2sos(*iirnotch(mains, 30, fs=fs))
    return sosfilt(notch, sosfilt(bp, x))

def find_baseline(file_path):
    folder = os.path.dirname(file_path)
    for name in ("00_baseline.csv", "00_baselineMeasure.csv"):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
    raise FileNotFoundError(f"No baseline file in {folder}")

def baseline_scale(path):
    base = pd.read_csv(path).iloc[:, 0].interpolate(limit_direction='both').to_numpy()
    x = clean(base, 50)[fs:]
    chunks = x[:len(x) // 400 * 400].reshape(-1, 400)
    return np.median(np.sqrt(np.mean(chunks**2, axis=1)))

# Combine files
file_list = []
for pattern in file_patterns:
    file_list.extend(glob.glob(pattern))

print(f"Found {len(file_list)} target files to process.\n")

for file_path in file_list:
    # Extract Patient ID automatically from the folder name
    folder_name = os.path.basename(os.path.dirname(file_path))
    patient_id = folder_name.split('_')[0] 

    trial_type = (
    "water" if "water" in file_path
    else "banana" if "banana" in file_path
    else "dry" if "dry" in file_path
    else "cough" if "cough" in file_path
    else "speech" if "speech" in file_path
    else "unknown"
    )
    
    data = pd.read_csv(file_path)
    sEMG = data.iloc[:, 0].to_numpy()
    if not np.isfinite(sEMG).all():
        sEMG = pd.Series(sEMG).interpolate(limit_direction='both').to_numpy()
    classification = data.iloc[:, 5].to_numpy()

    baseline_path = find_baseline(file_path)
    scale = 0.002 #baseline_scale(baseline_path)
    print(folder_name, os.path.basename(baseline_path), scale)
    sEMG = clean(sEMG, 50) / scale
    
    prev_rms = 0  

    recent_peaks = deque(maxlen=8)

    print(f"Processing file: {file_path} | Patient ID: {patient_id} | Trial Type: {trial_type}")
    
    for i in range(0, len(sEMG) - window_size+1, step):
        end = i + window_size
        window = sEMG[i:end]
        # Create long window
        center = i + window_size // 2
        long_start = max(0, center - half_long)
        long_end = min(len(sEMG), center + half_long)
        long_window = sEMG[long_start:long_end]

        window_labels = classification[i:end]

        if 2 in window_labels:
            label = 2
        else:
            vals, counts_arr = np.unique(window_labels, return_counts=True)
            label = int(vals[np.argmax(counts_arr)])
        
        # RMS
        rms = np.sqrt(np.mean(window**2))

        # Waveform length
        # Basically this takes the derivative of the signal array, takes the absolute values of each derivative, and sums them together. Measure of muscle activation!
        waveform = np.sum(np.abs(np.diff(window)))

        # Zero Crossing Rate
        zcr = np.nonzero(np.diff(np.sign(window)))[0].size / window_size
        
        # Mean/Median Frequency
        fft = np.abs(rfft(window))
        freqs = rfftfreq(window_size, 1/fs)
        fft_sum = np.sum(fft)
        
        if fft_sum > 1e-9:
            mean_freq = np.sum(freqs * fft) / fft_sum
            cumulative_sum = np.cumsum(fft)
            
            median_idx = np.searchsorted(cumulative_sum, fft_sum / 2)
            median_freq = freqs[median_idx]
        else:
            mean_freq = 0
            median_freq = 0

        # UPDATE: Include max amplitude + burst count + max onset slope + rms delta
        rectified = np.abs(window)
        envelope = np.convolve(rectified, np.ones(envelope_rate)/envelope_rate, mode='same')
        peaks = find_peaks(envelope, prominence=np.max(envelope)*0.3)
        burst_count = len(peaks[0])
        max_amplitude = np.max(rectified)
        

        # Slope from point 0 to the max amplitude point
        loc = np.argmax(envelope)
        max_onset_slope = (envelope[loc] - envelope[0]) / (loc + 1) if loc > 0 else 0
        rms_delta = rms - prev_rms
        prev_rms = rms

        # Next update: Include Willison Amplitude
        wamp_threshold = 1.0 # 0.05 * np.max(np.abs(sEMG[0:len(sEMG)//10]))
        willison_amplitude = np.sum(np.abs(np.diff(window)) >= wamp_threshold)

        # Next next update: Long window features
        clean2 = np.abs(long_window)
        envelope2 = np.convolve(clean2, np.ones(envelope_rate)/envelope_rate, mode='same')

        # Autocorrelation
        ac = correlate(envelope2, envelope2, mode='full')
        ac = ac[len(ac)//2:]
        ac = ac/(ac[0] + 1e-9)  # Normalize
        min_lag = int(min_period_s * fs)
        max_lag = int(max_period_s * fs)
        search_region = ac[min_lag:max_lag]

        ac_peak = np.max(search_region) if len(search_region) > 0 else 0

        # Burst
        peaks2 = find_peaks(envelope2, prominence=np.max(envelope2)*0.3)
        burst_count2 = len(peaks2[0])

        # Relative Prominence
        if len(recent_peaks) > 0:
            rel_prom = max_amplitude/np.mean(recent_peaks)
        else:
            rel_prom = 1.0
        recent_peaks.append(max_amplitude)

        # Peak falloff
        window_max = np.argmax(envelope)
        global_loc = i+ window_max
        end_loc = min(global_loc + int(0.5*fs), len(sEMG)-1)
        if end_loc <= global_loc:
            peak_falloff = 0
        else:
            peak_falloff = (envelope[window_max] - np.abs(sEMG[end_loc])) / (end_loc - global_loc)

        # Spike helper
        if len(recent_peaks) >=2:
            prev_peak_ratio = max_amplitude / recent_peaks[-2]
        else:
            prev_peak_ratio = 1.0

        # Update 10/12: Include permutation entropy and band power
        
        low_mask = (freqs >= 10) & (freqs <= 50)
        high_mask = (freqs >= 100) & (freqs <= 400)

        # Band power is basically the ratio of the sum of the FFT magnitudes in the high frequency band to the low frequency band
        low_power = np.sum(fft[low_mask]) if np.any(low_mask) else 0
        high_power = np.sum(fft[high_mask]) if np.any(high_mask) else 0

        band_power_ratio = low_power / (high_power + 1e-9)

        # Permutation entropy
        #perm_entropy = permutation_entropy(window)

        # Try spectral entropy instead of permutation entropy
        p = fft**2
        p = p/(p.sum()+1e-12)
        spectral_entropy = -np.sum(p*np.log2(p+1e-12))/np.log2(len(p))



        all_features.append({
            'id': patient_id,
            'trial_type': trial_type,
            'RMS': rms, 
            'Waveform': waveform, 
            'ZCR': zcr, 
            'MeanFreq': mean_freq, 
            'MedianFreq': median_freq,
            'MaxAmplitude': max_amplitude,
            'RelProminence': rel_prom,
            'BurstCount': burst_count,
            'MaxOnsetSlope': max_onset_slope,
            'RMSDelta': rms_delta,
            'WillisonAmplitude': willison_amplitude,
            'AutocorrPeak': ac_peak,
            'BurstCountLong': burst_count2,
            'PeakFalloff': peak_falloff,
            'SpikeHelper': prev_peak_ratio,
            'BandPowerRatio': band_power_ratio,
            'SpectralEntropy': spectral_entropy,
            'label': label,
            'file': file_path
        })

# Save master file
final = pd.DataFrame(all_features)
final.to_csv("final_master.csv", index=False)
