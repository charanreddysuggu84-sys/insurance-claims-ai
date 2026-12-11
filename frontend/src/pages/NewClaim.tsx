import { useState } from 'react';
import api from '../api';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { UploadCloud, CheckCircle, File as FileIcon, ChevronLeft, AlertCircle } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import toast from 'react-hot-toast';

export default function NewClaim() {
  const [files, setFiles] = useState<File[]>([]);
  const [policyholderName, setPolicyholderName] = useState('');
  const [policyholderEmail, setPolicyholderEmail] = useState('');
  const [policyNumber, setPolicyNumber] = useState('');
  const [claimType, setClaimType] = useState('');
  const [incidentDate, setIncidentDate] = useState('');
  const [incidentLocation, setIncidentLocation] = useState('');
  const [claimedAmount, setClaimedAmount] = useState('');
  const [incidentDescription, setIncidentDescription] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [isCreating, setIsCreating] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      setFiles(Array.from(e.target.files));
    }
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files) {
      setFiles(Array.from(e.dataTransfer.files));
    }
  };

  const canSubmit = files.length > 0 || (policyholderName.trim().length > 0 && claimType.trim().length > 0);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitError('');

    if (!canSubmit) {
      setSubmitError('Please upload at least one claim document or provide Policyholder Name and Claim Type.');
      return;
    }

    const payload: Record<string, any> = {};
    if (policyholderName.trim()) payload.policyholder_name = policyholderName.trim();
    if (policyholderEmail.trim()) payload.policyholder_email = policyholderEmail.trim();
    if (policyNumber.trim()) payload.policy_number = policyNumber.trim();
    if (claimType.trim()) payload.claim_type = claimType.trim();
    if (incidentDate.trim()) payload.incident_date = incidentDate.trim();
    if (incidentLocation.trim()) payload.incident_location = incidentLocation.trim();
    if (incidentDescription.trim()) payload.incident_description = incidentDescription.trim();
    if (claimedAmount.trim() !== '') {
      const parsed = Number(claimedAmount);
      if (Number.isNaN(parsed) || parsed < 0) {
        setSubmitError('Claimed amount must be a valid non-negative number.');
        return;
      }
      payload.claimed_amount = parsed;
    }

    setIsCreating(true);
    try {
      // 1. Create and persist claim
      const { data: claimData } = await api.post('/claims', payload);
      const claimId = claimData.claim_id;

      // 2. Upload documents if provided
      for (const file of files) {
        const formData = new FormData();
        formData.append('file', file);
        await api.post(`/claims/${claimId}/documents`, formData);
      }

      // 3. Start AI workflow when documents are attached
      if (files.length > 0) {
        await api.post(`/claims/${claimId}/process`);
      }

      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['claims'] }),
        queryClient.invalidateQueries({ queryKey: ['analytics'] }),
        queryClient.invalidateQueries({ queryKey: ['analytics_sidebar'] }),
      ]);

      toast.success(files.length > 0 ? 'Claim saved and AI triage started!' : 'Claim saved to database!');
      navigate(`/claims/${claimId}`);
    } catch (error: any) {
      console.error('Error creating claim:', error);
      const detail = error?.response?.data?.detail;
      const message = Array.isArray(detail)
        ? detail.map((d: any) => d.msg || JSON.stringify(d)).join(', ')
        : detail || 'Failed to create claim. Please verify your inputs and try again.';
      setSubmitError(message);
      toast.error(message);
    } finally {
      setIsCreating(false);
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.95, y: 20 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      transition={{ duration: 0.4, type: "spring", bounce: 0.2 }}
      className="max-w-3xl mx-auto tech-panel p-8 md:p-12 relative overflow-hidden"
    >
      <button onClick={() => navigate('/dashboard')} className="inline-flex items-center text-sm font-medium text-slate-500 hover:text-blue-600 transition-colors mb-6">
        <ChevronLeft className="w-4 h-4 mr-1" /> Back to Dashboard
      </button>

      <h2 className="text-4xl font-bold tracking-tight mb-3 text-slate-900">New Claim</h2>
      <p className="text-slate-500 mb-8 text-lg">Enter claim details and/or upload claim forms, estimates, and evidence documents.</p>

      {submitError && (
        <div className="mb-6 p-4 bg-rose-50 border border-rose-200 rounded-xl text-rose-700 text-sm flex items-start gap-3">
          <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" />
          <span>{submitError}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-6 relative z-10">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Policyholder Name</label>
            <input
              type="text"
              value={policyholderName}
              onChange={(e) => setPolicyholderName(e.target.value)}
              placeholder="e.g., Rajesh Kumar"
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Policyholder Email</label>
            <input
              type="email"
              value={policyholderEmail}
              onChange={(e) => setPolicyholderEmail(e.target.value)}
              placeholder="e.g., rajesh@example.com"
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Policy Number</label>
            <input
              type="text"
              value={policyNumber}
              onChange={(e) => setPolicyNumber(e.target.value)}
              placeholder="e.g., MOT-2026-9912"
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Claim Type</label>
            <select
              value={claimType}
              onChange={(e) => setClaimType(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            >
              <option value="">Auto-detect from documents</option>
              <option value="MOTOR">Motor</option>
              <option value="HEALTH">Health</option>
              <option value="PROPERTY">Property</option>
              <option value="TRAVEL">Travel</option>
              <option value="LIABILITY">Liability</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Incident Date</label>
            <input
              type="date"
              value={incidentDate}
              onChange={(e) => setIncidentDate(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Claimed Amount</label>
            <input
              type="number"
              min="0"
              step="0.01"
              value={claimedAmount}
              onChange={(e) => setClaimedAmount(e.target.value)}
              placeholder="e.g., 180000"
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Incident Location</label>
            <input
              type="text"
              value={incidentLocation}
              onChange={(e) => setIncidentLocation(e.target.value)}
              placeholder="e.g., Main Highway, Mumbai"
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 mb-1.5">Incident Description</label>
            <textarea
              rows={3}
              value={incidentDescription}
              onChange={(e) => setIncidentDescription(e.target.value)}
              placeholder="Brief summary of the incident..."
              className="w-full px-3.5 py-2.5 bg-white border border-slate-300 rounded-xl text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
            />
          </div>
        </div>

        <motion.div
          animate={{ scale: isDragging ? 1.02 : 1, borderColor: isDragging ? '#2563eb' : '#cbd5e1' }}
          className={`border-2 border-dashed rounded-xl p-8 text-center transition-colors cursor-pointer relative overflow-hidden
            ${isDragging ? 'bg-blue-50/50' : 'bg-slate-50 hover:bg-slate-100'}
          `}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          <input
            type="file"
            multiple
            onChange={handleFileChange}
            className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10"
            accept=".pdf,.docx,.doc,.jpg,.jpeg,.png"
          />
          <motion.div
            animate={{ y: isDragging ? -10 : 0 }}
            className="flex flex-col items-center pointer-events-none"
          >
            <div className={`p-4 rounded-xl mb-4 transition-colors border ${isDragging ? 'bg-blue-50 border-blue-200 text-blue-600' : 'bg-white border-slate-200 text-slate-400'}`}>
              <UploadCloud className="w-10 h-10" />
            </div>
            <p className="font-semibold text-lg text-slate-700 mb-1">
              {isDragging ? 'Drop documents here!' : 'Click or drag supporting documents here'}
            </p>
            <p className="text-sm text-slate-500">Supports PDF, DOCX, JPG, PNG (optional if submitting form details)</p>
          </motion.div>
        </motion.div>

        <AnimatePresence>
          {files.length > 0 && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="tech-panel p-5 overflow-hidden"
            >
              <h4 className="text-sm font-semibold mb-3 text-slate-600 uppercase tracking-wider">Selected Documents ({files.length})</h4>
              <ul className="space-y-3">
                {files.map((file, i) => (
                  <motion.li
                    initial={{ opacity: 0, x: -20 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: i * 0.1 }}
                    key={i}
                    className="flex items-center justify-between text-sm text-slate-700 bg-slate-50 p-3 px-4 border border-slate-200 border-l-4 border-l-slate-900 rounded-lg"
                  >
                    <div className="flex items-center gap-3">
                      <div className="p-1.5 text-slate-600">
                        <FileIcon className="w-4 h-4" />
                      </div>
                      <span className="font-mono text-slate-900">{file.name}</span>
                    </div>
                    <span className="text-xs font-mono font-bold text-slate-500 bg-white border border-slate-200 px-2 py-1 rounded-md">
                      {(file.size / 1024 / 1024).toFixed(2)} MB
                    </span>
                  </motion.li>
                ))}
              </ul>
            </motion.div>
          )}
        </AnimatePresence>

        <div className="flex justify-end pt-4">
          <motion.button
            whileHover={{ scale: (isCreating || !canSubmit) ? 1 : 1.02 }}
            whileTap={{ scale: (isCreating || !canSubmit) ? 1 : 0.98 }}
            type="submit"
            disabled={isCreating || !canSubmit}
            className="flex items-center gap-2 bg-slate-900 text-white px-8 py-3 rounded-xl font-bold text-sm tracking-widest uppercase shadow-sm disabled:opacity-50 transition-all hover:bg-slate-800"
          >
            {isCreating ? (
              <>
                <div className="animate-spin rounded-full h-5 w-5 border-2 border-white border-t-transparent"></div>
                Saving Claim...
              </>
            ) : (
              <>
                <CheckCircle className="w-5 h-5" />
                Submit Claim
              </>
            )}
          </motion.button>
        </div>
      </form>
    </motion.div>
  );
}
