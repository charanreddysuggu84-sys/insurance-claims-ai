import { useState, useEffect } from 'react';
import { useParams, Routes, Route, Link, useLocation, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../api';
import { Shield, FileText, AlertTriangle, GitMerge, ChevronLeft, Mail, Pencil, Trash2, Save, X, Upload, Play } from 'lucide-react';
import WorkflowStatus from '../components/WorkflowStatus';
import CoverageMatrix from '../components/CoverageMatrix';
import RiskPanel from '../components/RiskPanel';
import TriageReport from '../components/TriageReport';
import { motion, AnimatePresence } from 'framer-motion';
import toast from 'react-hot-toast';

const fetchClaim = async (id: string) => {
  const { data } = await api.get(`/claims/${id}`);
  return data;
};

export default function ClaimDetail() {
  const { id } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [isEditing, setIsEditing] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [isTriggering, setIsTriggering] = useState(false);
  const [editError, setEditError] = useState('');

  const [editForm, setEditForm] = useState({
    policyholder_name: '',
    policyholder_email: '',
    policy_number: '',
    claim_type: '',
    incident_date: '',
    incident_location: '',
    claimed_amount: '',
    incident_description: '',
  });

  const { data: claim, isLoading, isError, error } = useQuery({
    queryKey: ['claim', id],
    queryFn: () => fetchClaim(id!),
    refetchInterval: (query: any) => {
      const status = query?.state?.data?.state?.workflow_status;
      return status === 'RUNNING' ? 2000 : false;
    },
  });

  useEffect(() => {
    if (claim?.state) {
      const st = claim.state;
      const details = st.claim_details || {};
      const extracted = st.extracted_data || {};
      setEditForm({
        policyholder_name: details.policyholder_name ?? extracted.policyholder_name?.value ?? '',
        policyholder_email: details.policyholder_email ?? '',
        policy_number: details.policy_number ?? extracted.policy_number?.value ?? '',
        claim_type: details.claim_type ?? st.classification?.claim_type ?? extracted.claim_type?.value ?? '',
        incident_date: details.incident_date ?? extracted.incident_date?.value ?? '',
        incident_location: details.incident_location ?? extracted.incident_location?.value ?? '',
        claimed_amount: String(details.claimed_amount ?? extracted.claimed_amount?.value ?? ''),
        incident_description: details.incident_description ?? extracted.incident_description?.value ?? '',
      });
    }
  }, [claim]);

  if (isLoading) {
    return (
      <div className="flex justify-center items-center h-96">
        <div className="animate-spin rounded-full h-12 w-12 border-4 border-blue-600 border-t-transparent shadow-lg shadow-blue-500/20"></div>
      </div>
    );
  }

  if (isError || !claim) {
    const errMsg = (error as any)?.response?.data?.detail || 'Failed to load claim details.';
    return (
      <div className="tech-panel p-8 text-center space-y-4">
        <AlertTriangle className="w-10 h-10 text-rose-500 mx-auto" />
        <h3 className="text-lg font-bold text-slate-900">Unable to Load Claim</h3>
        <p className="text-sm text-slate-600 font-mono">{errMsg}</p>
        <Link to="/claims" className="inline-flex items-center px-4 py-2 bg-slate-900 text-white rounded-xl text-sm font-bold hover:bg-slate-800">
          Back to Claims
        </Link>
      </div>
    );
  }

  const tabs = [
    { id: 'workflow', label: 'Workflow AI', icon: GitMerge, path: '' },
    { id: 'coverage', label: 'Coverage Matrix', icon: Shield, path: 'coverage' },
    { id: 'risks', label: 'Fraud Detection', icon: AlertTriangle, path: 'risks' },
    { id: 'report', label: 'Triage Report', icon: FileText, path: 'report' },
    { id: 'email', label: 'Customer Email', icon: Mail, path: 'email' }
  ];

  const st = claim.state;
  const currentStatus = st.workflow_status;
  const details = st.claim_details || {};
  const extracted = st.extracted_data || {};

  const displayName = details.policyholder_name || extracted.policyholder_name?.value || 'Unknown Policyholder';
  const displayType = details.claim_type || st.classification?.claim_type || extracted.claim_type?.value || 'Unclassified';
  const displayPolicyNo = details.policy_number || extracted.policy_number?.value || 'Not provided';
  const displayAmount = details.claimed_amount ?? extracted.claimed_amount?.value ?? 'Not provided';
  const displayDate = details.incident_date || extracted.incident_date?.value || 'Not provided';
  const displayLocation = details.incident_location || extracted.incident_location?.value || 'Not provided';
  const displayDescription = details.incident_description || extracted.incident_description?.value || 'Not provided';

  const handleSaveUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    setEditError('');
    setIsSaving(true);
    try {
      const payload: Record<string, any> = {};
      if (editForm.policyholder_name.trim()) payload.policyholder_name = editForm.policyholder_name.trim();
      if (editForm.policyholder_email.trim()) payload.policyholder_email = editForm.policyholder_email.trim();
      if (editForm.policy_number.trim()) payload.policy_number = editForm.policy_number.trim();
      if (editForm.claim_type.trim()) payload.claim_type = editForm.claim_type.trim();
      if (editForm.incident_date.trim()) payload.incident_date = editForm.incident_date.trim();
      if (editForm.incident_location.trim()) payload.incident_location = editForm.incident_location.trim();
      if (editForm.incident_description.trim()) payload.incident_description = editForm.incident_description.trim();
      if (editForm.claimed_amount.trim() !== '') {
        const cleaned = Number(String(editForm.claimed_amount).replace(/[^\d.-]/g, ''));
        if (Number.isNaN(cleaned) || cleaned < 0) {
          setEditError('Claimed amount must be a valid non-negative number.');
          setIsSaving(false);
          return;
        }
        payload.claimed_amount = cleaned;
      }

      await api.put(`/claims/${id}`, payload);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['claim', id] }),
        queryClient.invalidateQueries({ queryKey: ['claims'] }),
        queryClient.invalidateQueries({ queryKey: ['analytics'] }),
      ]);
      setIsEditing(false);
      toast.success('Claim details updated in database.');
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      const msg = Array.isArray(detail) ? detail.map((d: any) => d.msg).join(', ') : detail || 'Failed to update claim.';
      setEditError(msg);
      toast.error(msg);
    } finally {
      setIsSaving(false);
    }
  };

  const handleDeleteClaim = async () => {
    if (!window.confirm('Are you sure you want to permanently delete this claim?')) return;
    setIsDeleting(true);
    try {
      await api.delete(`/claims/${id}`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['claims'] }),
        queryClient.invalidateQueries({ queryKey: ['analytics'] }),
        queryClient.invalidateQueries({ queryKey: ['analytics_sidebar'] }),
      ]);
      toast.success('Claim deleted.');
      navigate('/claims');
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Failed to delete claim.';
      toast.error(msg);
    } finally {
      setIsDeleting(false);
    }
  };

  const handleUploadDoc = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setIsUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      await api.post(`/claims/${id}/documents`, formData);
      await queryClient.invalidateQueries({ queryKey: ['claim', id] });
      toast.success(`Uploaded ${file.name}`);
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to upload document.');
    } finally {
      setIsUploading(false);
      e.target.value = '';
    }
  };

  const handleRunWorkflow = async () => {
    setIsTriggering(true);
    try {
      await api.post(`/claims/${id}/process`);
      await queryClient.invalidateQueries({ queryKey: ['claim', id] });
      toast.success('AI triage workflow started.');
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to start AI triage.');
    } finally {
      setIsTriggering(false);
    }
  };

  const canDelete = currentStatus !== 'RUNNING' && currentStatus !== 'APPROVED' && currentStatus !== 'REJECTED';

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className="space-y-6"
    >
      <Link to="/dashboard" className="inline-flex items-center text-sm font-medium text-slate-500 hover:text-blue-600 transition-colors mb-2">
        <ChevronLeft className="w-4 h-4 mr-1" /> Back to Dashboard
      </Link>

      <div className="tech-panel p-6 md:p-8 flex flex-col md:flex-row justify-between items-start md:items-center gap-4 relative">
        <div className="z-10">
          <h2 className="text-2xl font-bold tracking-tight mb-2 text-slate-900 uppercase">Claim Details</h2>
          <p className="text-slate-500 flex flex-wrap items-center gap-2 text-sm uppercase tracking-widest">
            <span className="font-mono bg-slate-100 px-2 py-1 border border-slate-200 text-slate-700 font-bold">
              {st.claim_number || id?.substring(0, 8)}
            </span>
            <span className="text-slate-300">•</span>
            <span className="font-bold text-slate-800">{displayName}</span>
            <span className="text-slate-300">•</span>
            <span>{displayType.replace('_', ' ')}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 z-10">
          <div className="flex items-center gap-3 bg-slate-50 p-2 pl-4 pr-2 border border-slate-200 rounded-xl">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-widest">Status</span>
            <span className={`px-3 py-1 text-xs font-mono font-bold uppercase tracking-widest border rounded-lg
              ${currentStatus === 'COMPLETED' ? 'bg-emerald-50 border-emerald-200 text-emerald-700' :
                currentStatus === 'RUNNING' ? 'bg-blue-50 border-blue-200 text-blue-700 animate-pulse' :
                'bg-slate-100 border-slate-200 text-slate-700'}`}>
              {currentStatus.replace('_', ' ')}
            </span>
          </div>
          {currentStatus !== 'RUNNING' && (
            <button
              onClick={() => setIsEditing(!isEditing)}
              className="flex items-center gap-1.5 px-3 py-2 bg-white border border-slate-200 text-slate-700 rounded-xl text-xs font-bold uppercase tracking-wider hover:bg-slate-50"
            >
              {isEditing ? <><X className="w-4 h-4" /> Cancel</> : <><Pencil className="w-4 h-4" /> Edit Details</>}
            </button>
          )}
          {canDelete && (
            <button
              onClick={handleDeleteClaim}
              disabled={isDeleting}
              className="flex items-center gap-1.5 px-3 py-2 bg-rose-50 border border-rose-200 text-rose-700 rounded-xl text-xs font-bold uppercase tracking-wider hover:bg-rose-100 disabled:opacity-50"
            >
              <Trash2 className="w-4 h-4" /> {isDeleting ? 'Deleting...' : 'Delete'}
            </button>
          )}
        </div>
      </div>

      {/* Persisted Claim Record & Documents Panel */}
      <div className="tech-panel p-6 space-y-5">
        {isEditing ? (
          <form onSubmit={handleSaveUpdate} className="space-y-4">
            <h3 className="text-sm font-bold uppercase tracking-widest text-slate-900">Edit Claim Information</h3>
            {editError && (
              <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-rose-700 text-xs font-mono">{editError}</div>
            )}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Policyholder Name</label>
                <input
                  type="text"
                  value={editForm.policyholder_name}
                  onChange={(e) => setEditForm({ ...editForm, policyholder_name: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Policyholder Email</label>
                <input
                  type="email"
                  value={editForm.policyholder_email}
                  onChange={(e) => setEditForm({ ...editForm, policyholder_email: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Policy Number</label>
                <input
                  type="text"
                  value={editForm.policy_number}
                  onChange={(e) => setEditForm({ ...editForm, policy_number: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Claim Type</label>
                <select
                  value={editForm.claim_type.toUpperCase()}
                  onChange={(e) => setEditForm({ ...editForm, claim_type: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                >
                  <option value="">Select type</option>
                  <option value="MOTOR">MOTOR</option>
                  <option value="HEALTH">HEALTH</option>
                  <option value="PROPERTY">PROPERTY</option>
                  <option value="TRAVEL">TRAVEL</option>
                  <option value="LIABILITY">LIABILITY</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Incident Date</label>
                <input
                  type="date"
                  value={editForm.incident_date}
                  onChange={(e) => setEditForm({ ...editForm, incident_date: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Claimed Amount</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={editForm.claimed_amount}
                  onChange={(e) => setEditForm({ ...editForm, claimed_amount: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div className="md:col-span-3">
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Incident Location</label>
                <input
                  type="text"
                  value={editForm.incident_location}
                  onChange={(e) => setEditForm({ ...editForm, incident_location: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
              <div className="md:col-span-3">
                <label className="block text-xs font-bold text-slate-500 uppercase mb-1">Incident Description</label>
                <textarea
                  rows={2}
                  value={editForm.incident_description}
                  onChange={(e) => setEditForm({ ...editForm, incident_description: e.target.value })}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm"
                />
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={isSaving}
                className="flex items-center gap-2 px-5 py-2 bg-slate-900 text-white rounded-xl text-xs font-bold uppercase tracking-wider hover:bg-slate-800 disabled:opacity-50"
              >
                <Save className="w-4 h-4" /> {isSaving ? 'Saving...' : 'Save Changes'}
              </button>
            </div>
          </form>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4 text-sm">
            <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Policy Number</p>
              <p className="font-mono font-semibold text-slate-900 mt-1">{displayPolicyNo}</p>
            </div>
            <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Claimed Amount</p>
              <p className="font-mono font-semibold text-slate-900 mt-1">{displayAmount}</p>
            </div>
            <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Incident Date</p>
              <p className="font-mono font-semibold text-slate-900 mt-1">{displayDate}</p>
            </div>
            <div className="bg-slate-50 p-3 rounded-xl border border-slate-200">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Incident Location</p>
              <p className="font-semibold text-slate-900 mt-1 truncate">{displayLocation}</p>
            </div>
            <div className="md:col-span-4 bg-slate-50 p-3 rounded-xl border border-slate-200">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Incident Description</p>
              <p className="text-slate-700 mt-1">{displayDescription}</p>
            </div>
          </div>
        )}

        <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-bold uppercase tracking-wider text-slate-500">Documents ({st.documents?.length || 0}):</span>
            {st.documents?.length > 0 ? st.documents.map((d: any, idx: number) => (
              <span key={d.document_id || idx} className="px-2.5 py-1 bg-slate-100 border border-slate-200 rounded-lg font-mono text-slate-700">
                {d.filename}
              </span>
            )) : (
              <span className="text-slate-400 font-mono">No documents attached yet</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <label className="flex items-center gap-1.5 px-3 py-1.5 bg-white border border-slate-200 rounded-lg text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer">
              <Upload className="w-3.5 h-3.5" /> {isUploading ? 'Uploading...' : 'Attach Doc'}
              <input type="file" className="hidden" accept=".pdf,.docx,.doc,.jpg,.jpeg,.png" onChange={handleUploadDoc} disabled={isUploading} />
            </label>
            {st.documents?.length > 0 && (currentStatus === 'CREATED' || currentStatus === 'FAILED') && (
              <button
                onClick={handleRunWorkflow}
                disabled={isTriggering}
                className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 text-white rounded-lg text-xs font-bold hover:bg-blue-700 disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" /> {isTriggering ? 'Starting...' : 'Run AI Triage'}
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="tech-panel flex flex-col">
        <div className="border-b border-slate-200 flex overflow-x-auto relative px-2 bg-slate-50">
          {tabs.map((tab) => {
            const isActive = location.pathname.endsWith(tab.path) || (tab.path === '' && location.pathname.endsWith(id!));
            return (
              <Link
                key={tab.id}
                to={`/claims/${id}${tab.path ? `/${tab.path}` : ''}`}
                className={`relative flex items-center gap-2 px-6 py-4 text-xs uppercase tracking-widest font-bold transition-colors whitespace-nowrap z-10
                  ${isActive ? 'text-slate-900' : 'text-slate-400 hover:text-slate-600'}`}
              >
                <tab.icon className={`w-4 h-4 ${isActive ? 'text-slate-900' : 'text-slate-400'}`} />
                {tab.label}
                {isActive && (
                  <motion.div
                    layoutId="activeTab"
                    className="absolute bottom-0 left-0 right-0 h-1 bg-blue-600 rounded-t-lg"
                    transition={{ type: "spring", stiffness: 400, damping: 30 }}
                  />
                )}
              </Link>
            )
          })}
        </div>
        
        <div className="p-6 md:p-8 bg-white min-h-[500px]">
          <AnimatePresence mode="wait">
            <Routes location={location} key={location.pathname}>
              <Route path="" element={<AnimatedRoute><WorkflowStatus claim={claim} /></AnimatedRoute>} />
              <Route path="coverage" element={<AnimatedRoute><CoverageMatrix coverage={claim.state.coverage_assessment} /></AnimatedRoute>} />
              <Route path="risks" element={<AnimatedRoute><RiskPanel fraud={claim.state.fraud_assessment} /></AnimatedRoute>} />
              <Route path="report" element={<AnimatedRoute><TriageReport claim={claim} /></AnimatedRoute>} />
              <Route path="email" element={<AnimatedRoute><EmailPanel emailContent={claim.state.customer_communication} /></AnimatedRoute>} />
            </Routes>
          </AnimatePresence>
        </div>
      </div>
    </motion.div>
  );
}

function EmailPanel({ emailContent }: { emailContent?: string }) {
  if (!emailContent) {
    return (
      <div className="flex flex-col items-center justify-center h-64 text-slate-400">
        <Mail className="w-12 h-12 mb-4 opacity-50" />
        <p>No communication drafted yet.</p>
        <p className="text-sm">The email will be generated once the AI triage is complete.</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between border-b border-slate-200 pb-4">
        <h3 className="text-lg font-bold text-slate-900 flex items-center gap-2 uppercase tracking-widest">
          <Mail className="w-5 h-5 text-slate-600" /> Drafted Customer Email
        </h3>
        <span className="px-2 py-1 bg-amber-50 text-amber-700 border border-amber-200 rounded-lg text-xs font-mono font-bold uppercase tracking-wider">Draft</span>
      </div>
      <div className="tech-panel p-6 border-l-4 border-l-slate-900 whitespace-pre-wrap font-mono text-sm text-slate-800 leading-relaxed">
        {emailContent}
      </div>
    </div>
  );
}

function AnimatedRoute({ children }: { children: React.ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 15 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -15 }}
      transition={{ duration: 0.3 }}
    >
      {children}
    </motion.div>
  );
}
